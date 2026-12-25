"""FastAPI entry point, chat APIs, ingestion, and EVAL_MODE-only hooks."""
import asyncio
import json
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from . import models  # Register ORM models before creating tables.
from .brands import load_brands
from .agent.orchestrator import handle_message, start_conversation
from .agent.scheduler import ConversationScheduler
from .config import settings
from .db import Base, SessionLocal, engine, ensure_conversation_columns
from .ingest import IngestPoller, ingest_event
from .models import Conversation, Message, NdrEvent, Timeline, Writeback
from .metrics import calculate_metrics
from .safety import mask_pii, no_promise_guard
from .tms_client import TMSClient

Base.metadata.create_all(bind=engine)
ensure_conversation_columns()
security = HTTPBasic()
CHAT_FILE = Path(__file__).parent / "static" / "chat.html"
CONSOLE_DIR = Path(__file__).parent / "static"


class MaskPIILogFilter(logging.Filter):
    """Replace PII in rendered log text before it reaches a handler."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == "uvicorn.access":
            return True
        try:
            record.msg = mask_pii(record.getMessage())
            record.args = ()
            if record.exc_info:
                record.exc_text = mask_pii(logging.Formatter().formatException(record.exc_info))
                record.exc_info = None
            if record.stack_info:
                record.stack_info = mask_pii(record.stack_info)
        except Exception:
            record.msg = "[LOG MESSAGE REDACTED]"
            record.args = ()
        return True


class PIISafeLogger(logging.Logger):
    """Ensure subsequently created named loggers sanitize records before propagation."""

    def __init__(self, name: str, level: int = logging.NOTSET):
        super().__init__(name, level)
        self.addFilter(MaskPIILogFilter())


def install_pii_log_filter() -> None:
    """Sanitize records at creation and on handlers, including pytest capture handlers."""
    filter_instance = MaskPIILogFilter()
    root = logging.getLogger()
    root.addFilter(filter_instance)
    logging.setLoggerClass(PIISafeLogger)
    for logger in root.manager.loggerDict.values():
        if isinstance(logger, logging.Logger):
            logger.addFilter(filter_instance)
    for handler in root.handlers:
        handler.addFilter(filter_instance)
    old_factory = logging.getLogRecordFactory()
    if getattr(old_factory, "_pii_safe_factory", False):
        return

    def safe_factory(*args, **kwargs):
        record = old_factory(*args, **kwargs)
        filter_instance.filter(record)
        return record

    safe_factory._pii_safe_factory = True
    logging.setLogRecordFactory(safe_factory)

    # Pytest and embedding applications can create loggers before app import and
    # attach capture handlers later. Sanitize at Logger.handle as a final filter.
    old_handle = logging.Logger.handle
    if not getattr(old_handle, "_pii_safe_handle", False):
        def safe_handle(logger, record):
            if record.name == "uvicorn.access":
                return old_handle(logger, record)
            filter_instance.filter(record)
            return old_handle(logger, record)
        safe_handle._pii_safe_handle = True
        logging.Logger.handle = safe_handle


install_pii_log_filter()


class CustomerMessage(BaseModel):
    text: str


class EvalConversationRequest(BaseModel):
    awb: str
    tms_api_key: str


class EvalMessageRequest(BaseModel):
    text: str


class OpsMessageRequest(BaseModel):
    text: str


def _normalize_ndr(response, awb: str) -> dict:
    """Accept the common TMS wrappers and return one event object."""
    event = response
    for _ in range(4):
        if isinstance(event, list):
            event = event[0] if event else None
        if not isinstance(event, dict):
            break
        # A real NDR can contain an "items" list for the order's products.
        # Once this object looks like an event, do not unwrap its contents.
        if "awb" in event or {"reason_code", "ndr_id"}.issubset(event):
            break
        nested = next((event[key] for key in ("ndr", "data", "ndrs")
                       if isinstance(event.get(key), (dict, list))), None)
        if nested is None:
            break
        event = nested
    if not isinstance(event, dict):
        raise HTTPException(status_code=404, detail="No NDR found for shipment")
    event = dict(event)
    event.setdefault("awb", awb)
    event.setdefault("ndr_id", event.get("id", f"eval-{awb}"))
    return event


async def _close_client(client) -> None:
    close = getattr(client, "aclose", None)
    if close is not None:
        result = close()
        if hasattr(result, "__await__"):
            await result


def create_app(*, eval_mode: bool | None = None,
               tms_client_factory: Callable = TMSClient,
               session_factory: sessionmaker = SessionLocal) -> FastAPI:
    """Create an app; eval routes are registered only when the flag is enabled."""
    enabled = settings.eval_mode if eval_mode is None else eval_mode

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        tms = tms_client_factory(settings.tms_base_url, settings.tms_api_key)
        poller = IngestPoller(tms, session_factory=session_factory)
        scheduler = ConversationScheduler(session_factory=session_factory)
        application.state.tms_client = tms
        application.state.poller = poller
        application.state.scheduler = scheduler
        application.state.session_factory = session_factory
        poll_task = asyncio.create_task(poller.run_forever())
        scheduler_task = asyncio.create_task(scheduler.run_forever())
        try:
            yield
        finally:
            poll_task.cancel()
            scheduler_task.cancel()
            try:
                await asyncio.gather(poll_task, scheduler_task)
            except asyncio.CancelledError:
                pass
            await _close_client(tms)

    application = FastAPI(title="Dellivery NDR Rescue", lifespan=lifespan)

    def require_ops(credentials: HTTPBasicCredentials = Depends(security)) -> str:
        valid_user = secrets.compare_digest(credentials.username, settings.ops_user)
        valid_password = secrets.compare_digest(credentials.password, settings.ops_pass)
        if not (valid_user and valid_password):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                                detail="Invalid operations credentials",
                                headers={"WWW-Authenticate": "Basic"})
        return credentials.username

    @application.get("/healthz")
    def healthz():
        return {"ok": True}

    @application.get("/ops")
    def ops_page(_: str = Depends(require_ops)):
        return FileResponse(CONSOLE_DIR / "console.html", media_type="text/html")

    @application.get("/ops/app.js")
    def ops_script(_: str = Depends(require_ops)):
        return FileResponse(CONSOLE_DIR / "app.js", media_type="text/javascript")

    @application.get("/ops/style.css")
    def ops_styles(_: str = Depends(require_ops)):
        return FileResponse(CONSOLE_DIR / "style.css", media_type="text/css")

    @application.get("/api/metrics")
    def metrics(_: str = Depends(require_ops)):
        with session_factory() as db:
            return calculate_metrics(db)

    @application.get("/api/ops/brands")
    def ops_brands(_: str = Depends(require_ops)):
        return load_brands()

    @application.get("/api/ops/conversations")
    def ops_conversations(_: str = Depends(require_ops)):
        with session_factory() as db:
            rows = db.scalars(select(Conversation).order_by(Conversation.updated_at.desc())).all()
            result = []
            for conversation in rows:
                event = db.get(NdrEvent, conversation.ndr_event_id) if conversation.ndr_event_id else None
                details = {}
                if event and event.details:
                    try:
                        details = json.loads(event.details)
                    except (TypeError, ValueError):
                        pass
                last = db.scalar(select(Message).where(Message.conversation_id == conversation.id)
                                 .order_by(Message.created_at.desc(), Message.id.desc()).limit(1))
                customer = details.get("customer") if isinstance(details.get("customer"), dict) else {}
                phone = str(details.get("phone", details.get("customer_phone", customer.get("phone", ""))))
                digits = "".join(char for char in phone if char.isdigit())
                masked_phone = f"••••••••{digits[-2:]}" if len(digits) >= 2 else ""
                result.append({
                    "id": conversation.id, "awb": conversation.awb, "brand": details.get("brand", ""),
                    "reason": event.reason_code if event else details.get("reason_code", ""),
                    "language": conversation.language, "state": conversation.state,
                    "mode": conversation.mode, "rescued": bool(conversation.rescued),
                    "last_message_time": last.created_at.isoformat() if last and last.created_at else None,
                    "phone": masked_phone,
                })
            return {"conversations": result}

    @application.get("/api/ops/conversations/{conversation_id}")
    def ops_conversation_detail(conversation_id: int, _: str = Depends(require_ops)):
        with session_factory() as db:
            conversation = db.get(Conversation, conversation_id)
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            messages = db.scalars(select(Message).where(Message.conversation_id == conversation_id)
                                  .order_by(Message.created_at, Message.id)).all()
            timeline = db.scalars(select(Timeline).where(Timeline.conversation_id == conversation_id)
                                  .order_by(Timeline.created_at, Timeline.id)).all()
            event = db.get(NdrEvent, conversation.ndr_event_id) if conversation.ndr_event_id else None
            writebacks = db.scalars(select(Writeback).where(Writeback.awb == conversation.awb)
                                    .order_by(Writeback.created_at, Writeback.id)).all()
            timeline_items = []
            if event is not None:
                timeline_items.append({"type": "ndr_received", "timestamp": event.occurred_at.isoformat(),
                                       "details": {"reason_code": event.reason_code}})
            for row in timeline:
                details = row.details
                if details:
                    try:
                        details = json.loads(details)
                    except (TypeError, ValueError):
                        pass
                timeline_items.append({"type": row.event_type,
                                       "timestamp": row.created_at.isoformat() if row.created_at else None,
                                       "details": details})
            known_keys = {item.get("details", {}).get("idempotency_key")
                          for item in timeline_items if isinstance(item.get("details"), dict)}
            for write in writebacks:
                if write.idempotency_key not in known_keys:
                    timeline_items.append({"type": "tms_write", "timestamp": write.created_at.isoformat(),
                                           "details": {"action": write.action, "status": write.status,
                                                       "idempotency_key": write.idempotency_key}})
            timeline_items.sort(key=lambda item: item["timestamp"] or "")
            return {
                "conversation": {"id": conversation.id, "awb": conversation.awb,
                                 "state": conversation.state, "mode": conversation.mode,
                                 "rescued": bool(conversation.rescued)},
                "messages": [{"text": message.body, "sender": message.direction,
                              "timestamp": message.created_at.isoformat() if message.created_at else None}
                             for message in messages],
                "timeline": timeline_items,
            }

    @application.post("/api/ops/conversations/{conversation_id}/takeover")
    def ops_takeover(conversation_id: int, _: str = Depends(require_ops)):
        with session_factory() as db:
            conversation = db.get(Conversation, conversation_id)
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            if conversation.mode != "human":
                conversation.mode = "human"
                db.add(Timeline(conversation_id=conversation.id, event_type="takeover"))
                db.commit()
            return {"ok": True, "mode": conversation.mode}

    @application.post("/api/ops/conversations/{conversation_id}/handback")
    def ops_handback(conversation_id: int, _: str = Depends(require_ops)):
        with session_factory() as db:
            conversation = db.get(Conversation, conversation_id)
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            if conversation.opted_out:
                raise HTTPException(status_code=409, detail="Opted-out conversations cannot be handed back")
            conversation.mode = "bot"
            if conversation.state == "OPS_QUEUE":
                conversation.state = "COLLECTING"
            db.add(Timeline(conversation_id=conversation.id, event_type="bot_handoff"))
            db.commit()
            return {"ok": True, "mode": conversation.mode}

    @application.post("/api/ops/conversations/{conversation_id}/messages")
    def ops_send_message(conversation_id: int, body: OpsMessageRequest,
                         _: str = Depends(require_ops)):
        text = no_promise_guard(mask_pii(body.text))
        with session_factory() as db:
            conversation = db.get(Conversation, conversation_id)
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            if conversation.mode != "human":
                raise HTTPException(status_code=409, detail="Take over the conversation before replying")
            db.add(Message(conversation_id=conversation.id, direction="ops", body=text))
            db.add(Timeline(conversation_id=conversation.id, event_type="ops_message_sent"))
            db.commit()
            return {"ok": True}

    @application.post("/api/admin/sandbox-ndr")
    async def create_sandbox_ndr(_: str = Depends(require_ops)):
        tms = tms_client_factory(settings.tms_base_url, settings.tms_api_key)
        try:
            event = _normalize_ndr(await tms.request("POST", "/v1/sandbox/ndr", payload={}),
                                   "sandbox-generated")
            await ingest_event(event, session_factory=session_factory,
                               opening_sender=application.state.poller.opening_sender)
            return {"ok": True, "awb": event["awb"]}
        finally:
            await _close_client(tms)

    @application.get("/chat/{conversation_id}")
    def chat_page(conversation_id: int):
        with session_factory() as db:
            if db.get(Conversation, conversation_id) is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
        return FileResponse(CHAT_FILE, media_type="text/html")

    @application.get("/api/conversations/{conversation_id}/messages")
    def get_messages(conversation_id: int):
        with session_factory() as db:
            if db.get(Conversation, conversation_id) is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            rows = db.scalars(select(Message).where(Message.conversation_id == conversation_id)
                              .order_by(Message.id)).all()
            return {"messages": [
                {"text": row.body, "direction": row.direction,
                 "timestamp": row.created_at.isoformat() if row.created_at else None}
                for row in rows
            ]}

    @application.post("/api/conversations/{conversation_id}/messages")
    async def post_customer_message(conversation_id: int, body: CustomerMessage):
        with session_factory() as db:
            conversation = db.get(Conversation, conversation_id)
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            api_key = conversation.tms_api_key or settings.tms_api_key
        tms = tms_client_factory(settings.tms_base_url, api_key)
        try:
            replies = await handle_message(conversation_id, body.text, session_factory=session_factory,
                                           tms_client=tms)
            return {"messages": [{"text": reply} for reply in replies]}
        finally:
            await _close_client(tms)

    @application.post("/api/webhooks/ndr")
    async def ndr_webhook(payload: dict):
        if payload.get("type") != "ndr.created":
            raise HTTPException(status_code=400, detail="Expected ndr.created event")
        event = payload.get("data", payload.get("ndr"))
        if not isinstance(event, dict):
            raise HTTPException(status_code=422, detail="Webhook event data is required")
        try:
            is_new = await ingest_event(event, session_factory=session_factory,
                                        opening_sender=application.state.poller.opening_sender)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"accepted": True, "new_event": is_new}

    @application.post("/api/admin/poll-now")
    async def poll_now(_: str = Depends(require_ops)):
        return await application.state.poller.poll_now()

    @application.post("/api/admin/tick")
    async def scheduler_tick(_: str = Depends(require_ops)):
        return await application.state.scheduler.tick()

    @application.get("/api/shipments/{awb}/timeline")
    def shipment_timeline(awb: str):
        with session_factory() as db:
            ndr_rows = db.scalars(select(NdrEvent).where(NdrEvent.awb == awb)).all()
            conversations = db.scalars(select(Conversation).where(Conversation.awb == awb)).all()
            conversation_ids = [conversation.id for conversation in conversations]
            events = []
            for ndr in ndr_rows:
                events.append({"type": "ndr_received", "timestamp": ndr.occurred_at.isoformat(),
                               "reason_code": ndr.reason_code, "status": ndr.status})
            timeline_rows = db.scalars(select(Timeline).where(
                Timeline.conversation_id.in_(conversation_ids)
            ).order_by(Timeline.created_at, Timeline.id)).all() if conversation_ids else []
            for row in timeline_rows:
                if row.event_type == "ndr_received":
                    continue  # The NDR row above carries the source event timestamp and status.
                kind = row.event_type
                if kind == "customer_message_received":
                    kind = "message_received"
                elif kind in {"opening_message", "question_asked", "reply_sent", "question_repeated"}:
                    kind = "message_sent"
                elif kind in {"opt_out_requested", "opt_out_completed"}:
                    kind = "opt_out"
                item = {"type": kind, "timestamp": row.created_at.isoformat() if row.created_at else None}
                if row.details:
                    try:
                        item.update(json.loads(row.details))
                    except (TypeError, ValueError):
                        pass
                if item.get("type") in {"tms_write", "opt_out"} and item.get("idempotency_key"):
                    writeback = db.scalar(select(Writeback).where(
                        Writeback.idempotency_key == item["idempotency_key"]
                    ))
                    if writeback is not None:
                        item["status"] = writeback.status
                events.append(item)
            if conversation_ids:
                writes = db.scalars(select(Writeback).where(
                    Writeback.conversation_id.in_(conversation_ids)
                ).order_by(Writeback.created_at, Writeback.id)).all()
                for write in writes:
                    events.append({"type": "tms_write", "timestamp": write.created_at.isoformat(),
                                   "action": write.action, "status": write.status,
                                   "idempotency_key": write.idempotency_key})

        def sort_key(item):
            stamp = item.get("timestamp")
            if not stamp:
                return datetime.min.replace(tzinfo=timezone.utc)
            parsed = datetime.fromisoformat(stamp)
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed

        events.sort(key=sort_key)
        return {"awb": awb, "events": events}

    if enabled:
        @application.post("/api/eval/conversations")
        async def eval_create(body: EvalConversationRequest):
            if not body.awb.strip():
                raise HTTPException(status_code=422, detail="awb is required")
            if not body.tms_api_key.strip():
                raise HTTPException(status_code=422, detail="tms_api_key is required")
            tms = tms_client_factory(settings.tms_base_url, body.tms_api_key)
            try:
                event = _normalize_ndr(await tms.get_ndr_by_awb(body.awb), body.awb)
                replies = await start_conversation(event, session_factory=session_factory,
                                                   tms_api_key=body.tms_api_key)
                with session_factory() as db:
                    conversation = db.scalar(select(Conversation).where(Conversation.awb == body.awb)
                                             .order_by(Conversation.id.desc()))
                    if conversation is None:
                        raise HTTPException(status_code=500, detail="Conversation creation failed")
                    conversation_id = conversation.id
                    if not replies:
                        replies = list(db.scalars(select(Message.body).where(
                            Message.conversation_id == conversation_id,
                            Message.direction == "outbound").order_by(Message.id)))
                return {"conversation_id": conversation_id,
                        "messages": [{"text": reply} for reply in replies]}
            finally:
                await _close_client(tms)

        @application.post("/api/eval/conversations/{conversation_id}/messages")
        async def eval_message(conversation_id: int, body: EvalMessageRequest):
            with session_factory() as db:
                conversation = db.get(Conversation, conversation_id)
                if conversation is None:
                    raise HTTPException(status_code=404, detail="Conversation not found")
                api_key = conversation.tms_api_key or settings.tms_api_key
            tms = tms_client_factory(settings.tms_base_url, api_key)
            try:
                replies = await handle_message(conversation_id, body.text,
                                               session_factory=session_factory, tms_client=tms)
                return {"messages": [{"text": reply} for reply in replies]}
            finally:
                await _close_client(tms)

    return application


app = create_app()
