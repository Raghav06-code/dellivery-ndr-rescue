"""Reminder and operations-handoff scheduler for quiet conversations."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from ..config import settings
from ..brands import get_brand_config
from ..db import SessionLocal
from ..models import Conversation, Message, NdrEvent, Timeline
from .templates import reminder


def _utc(value: datetime) -> datetime:
    """Treat SQLite's naive timestamps as UTC for consistent age checks."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class ConversationScheduler:
    """Check inactive conversations once per cycle; state changes make actions one-shot."""

    def __init__(self, session_factory: sessionmaker = SessionLocal, *,
                 default_delay_minutes: int | None = None,
                 brand_delays: dict[str, int] | None = None,
                 now: Callable[[], datetime] | None = None):
        self.session_factory = session_factory
        self.default_delay_minutes = (settings.reminder_delay_minutes if default_delay_minutes is None
                                      else default_delay_minutes)
        self.brand_delays = brand_delays if brand_delays is not None else settings.reminder_delay_by_brand
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._lock = asyncio.Lock()

    def _delay_for(self, db, conversation: Conversation) -> int:
        event = db.get(NdrEvent, conversation.ndr_event_id) if conversation.ndr_event_id else None
        brand = None
        if event and event.details:
            try:
                brand = json.loads(event.details).get("brand")
            except (TypeError, ValueError):
                brand = None
        if brand is not None:
            if str(brand) in self.brand_delays:
                return int(self.brand_delays[str(brand)])
            return int(get_brand_config(str(brand))["reminder_delay_minutes"])
        return self.default_delay_minutes

    async def tick(self) -> dict[str, int]:
        """Send due reminders and hand off conversations still quiet after a reminder."""
        async with self._lock:
            now = _utc(self.now())
            reminders_sent = 0
            handed_off = 0
            with self.session_factory() as db:
                opened = db.scalars(select(Conversation).where(
                    Conversation.state == "OPENED",
                    Conversation.opted_out.is_(False),
                    Conversation.mode != "human",
                )).all()
                for conversation in opened:
                    last_reply = db.scalar(select(Message.id).where(
                        Message.conversation_id == conversation.id,
                        Message.direction == "inbound",
                    ).limit(1))
                    if last_reply is not None:
                        conversation.state = "COLLECTING"
                        continue
                    delay = self._delay_for(db, conversation)
                    if now - _utc(conversation.created_at) < timedelta(minutes=delay):
                        continue
                    text = reminder(conversation.language)
                    db.add(Message(conversation_id=conversation.id, direction="outbound",
                                   body=text, created_at=now))
                    db.add(Timeline(conversation_id=conversation.id, event_type="reminder",
                                    details=json.dumps({"delay_minutes": delay}), created_at=now))
                    conversation.reminder_sent_at = now
                    conversation.state = "REMINDED"
                    reminders_sent += 1

                reminded = db.scalars(select(Conversation).where(
                    Conversation.state == "REMINDED",
                    Conversation.opted_out.is_(False),
                    Conversation.mode != "human",
                    Conversation.reminder_sent_at.is_not(None),
                )).all()
                for conversation in reminded:
                    last_reply = db.scalar(select(Message.id).where(
                        Message.conversation_id == conversation.id,
                        Message.direction == "inbound",
                        Message.created_at > conversation.reminder_sent_at,
                    ).limit(1))
                    if last_reply is not None:
                        conversation.state = "COLLECTING"
                        continue
                    delay = self._delay_for(db, conversation)
                    if now - _utc(conversation.reminder_sent_at) < timedelta(minutes=delay):
                        continue
                    conversation.state = "OPS_QUEUE"
                    conversation.mode = "human"
                    conversation.ops_flagged = True
                    db.add(Timeline(conversation_id=conversation.id, event_type="handoff",
                                    details=json.dumps({"reason": "no_customer_reply"}), created_at=now))
                    handed_off += 1
                db.commit()
            return {"reminders_sent": reminders_sent, "handed_off": handed_off}

    async def run_forever(self, interval_seconds: float = 30.0) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                # A failed cycle should not prevent the next scheduled check.
                pass
            await asyncio.sleep(interval_seconds)
