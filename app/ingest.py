"""Poll and webhook ingestion for NDR events."""
import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from .agent.language import initial_language
from .db import SessionLocal
from .models import Conversation, NdrEvent, Timeline
from .orchestrator import send_opening_message


def _event_id(event: dict[str, Any]) -> str:
    value = event.get("ndr_id", event.get("id"))
    if value is None or str(value).strip() == "":
        raise ValueError("NDR event must include ndr_id or id")
    return str(value)


def _event_time(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


async def ingest_event(
    event: dict[str, Any],
    *,
    session_factory: sessionmaker = SessionLocal,
    opening_sender: Callable[..., Any] = send_opening_message,
) -> bool:
    """Upsert one NDR. Return true only when this call inserted a new event."""
    ndr_id = _event_id(event)
    awb = str(event.get("awb", event.get("shipment_awb", ""))).strip()
    if not awb:
        raise ValueError("NDR event must include awb")
    details = json.dumps(event, sort_keys=True, ensure_ascii=False, default=str)

    with session_factory() as db:
        row = db.scalar(select(NdrEvent).where(NdrEvent.ndr_id == ndr_id))
        is_new = row is None
        if row is None:
            row = NdrEvent(ndr_id=ndr_id, awb=awb)
            db.add(row)
        row.awb = awb
        row.status = str(event.get("status", "open"))
        row.reason_code = event.get("reason_code", event.get("reason"))
        row.details = details
        row.occurred_at = _event_time(event.get("occurred_at") or event.get("attempted_at")
                                      or event.get("created_at"))

        try:
            db.flush()
        except IntegrityError:
            # A webhook and poll can race. The unique ndr_id makes only one the creator.
            db.rollback()
            row = db.scalar(select(NdrEvent).where(NdrEvent.ndr_id == ndr_id))
            if row is None:
                raise
            row.awb = awb
            row.status = str(event.get("status", "open"))
            row.reason_code = event.get("reason_code", event.get("reason"))
            row.details = details
            row.occurred_at = _event_time(event.get("occurred_at") or event.get("attempted_at")
                                          or event.get("created_at"))
            is_new = False

        conversation_id = None
        if is_new:
            customer = event.get("customer") if isinstance(event.get("customer"), dict) else {}
            address = event.get("address") if isinstance(event.get("address"), dict) else {}
            preferred_language = event.get("preferred_language") or customer.get("preferred_language")
            city = event.get("city") or address.get("city")
            language = initial_language(preferred_language, city)
            conversation = Conversation(ndr_event_id=row.id, awb=awb, language=language,
                                        state="NEW", status="open")
            db.add(conversation)
            db.flush()
            db.add(Timeline(conversation_id=conversation.id, event_type="ndr_received",
                            details=json.dumps({"ndr_id": ndr_id})))
            conversation_id = conversation.id
        db.commit()

    if is_new and conversation_id is not None:
        # The orchestrator stores the outbound opening in the message log. A transport
        # adapter can deliver queued outbound messages without changing ingestion.
        await opening_sender(conversation_id, session_factory)
    return is_new


class IngestPoller:
    """Poll source-of-truth NDR listings at most once per configured interval."""

    def __init__(self, tms_client, session_factory: sessionmaker = SessionLocal,
                 interval_seconds: float = 60.0, opening_sender=send_opening_message,
                 monotonic: Callable[[], float] = time.monotonic):
        self.tms_client = tms_client
        self.session_factory = session_factory
        self.interval_seconds = interval_seconds
        self.opening_sender = opening_sender
        self.monotonic = monotonic
        self.last_poll_started: float | None = None
        self._lock = asyncio.Lock()

    async def poll_now(self) -> dict[str, int | bool]:
        async with self._lock:
            now = self.monotonic()
            if self.last_poll_started is not None and now - self.last_poll_started < self.interval_seconds:
                return {"polled": False, "new_events": 0, "updated_events": 0}
            # Stamp before the network call so failures and manual requests also respect the limit.
            self.last_poll_started = now
            new_events = 0
            updated_events = 0
            async for event in self.tms_client.list_open_ndrs():
                created = await ingest_event(event, session_factory=self.session_factory,
                                             opening_sender=self.opening_sender)
                new_events += int(created)
                updated_events += int(not created)
            return {"polled": True, "new_events": new_events, "updated_events": updated_events}

    async def run_forever(self) -> None:
        while True:
            try:
                await self.poll_now()
            except Exception:
                # A failed poll must not stop future polls; event contents are never logged.
                pass
            await asyncio.sleep(self.interval_seconds)
