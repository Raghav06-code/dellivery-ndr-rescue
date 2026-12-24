import asyncio
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent.scheduler import ConversationScheduler
from app.db import Base
from app.models import Conversation, Message, NdrEvent, Timeline


def _database():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)


def test_reminder_once_then_handoff_once_with_simulated_time():
    async def scenario():
        engine, factory = _database()
        now = [datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)]
        try:
            with factory() as db:
                event = NdrEvent(ndr_id="NDR-SCHED-1", awb="AWB-SCHED-1",
                                 details=json.dumps({"brand": "Brand A"}))
                db.add(event)
                db.flush()
                conversation = Conversation(ndr_event_id=event.id, awb=event.awb, language="en",
                                            state="OPENED", mode="bot",
                                            created_at=now[0] - timedelta(minutes=15))
                db.add(conversation)
                db.commit()
                conversation_id = conversation.id

            scheduler = ConversationScheduler(factory, default_delay_minutes=30,
                                              brand_delays={"Brand A": 15}, now=lambda: now[0])
            assert await scheduler.tick() == {"reminders_sent": 1, "handed_off": 0}
            assert await scheduler.tick() == {"reminders_sent": 0, "handed_off": 0}
            with factory() as db:
                conversation = db.get(Conversation, conversation_id)
                assert conversation.state == "REMINDED"
                assert conversation.reminder_sent_at.replace(tzinfo=timezone.utc) == now[0]
                assert db.scalar(select(func.count()).select_from(Message).where(
                    Message.conversation_id == conversation_id,
                    Message.direction == "outbound")) == 1

            now[0] += timedelta(minutes=14)
            assert await scheduler.tick() == {"reminders_sent": 0, "handed_off": 0}
            now[0] += timedelta(minutes=1)
            assert await scheduler.tick() == {"reminders_sent": 0, "handed_off": 1}
            assert await scheduler.tick() == {"reminders_sent": 0, "handed_off": 0}
            with factory() as db:
                conversation = db.get(Conversation, conversation_id)
                assert conversation.state == "OPS_QUEUE" and conversation.mode == "human"
                event_types = list(db.scalars(select(Timeline.event_type).where(
                    Timeline.conversation_id == conversation_id)))
                assert event_types.count("reminder") == 1
                assert event_types.count("handoff") == 1
        finally:
            engine.dispose()

    asyncio.run(scenario())


def test_scheduler_never_reminds_opted_out_or_human_conversations():
    async def scenario():
        engine, factory = _database()
        now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
        try:
            with factory() as db:
                for ndr_id, awb, mode, opted_out in (
                    ("NDR-HUMAN", "AWB-HUMAN", "human", False),
                    ("NDR-STOP", "AWB-STOP", "bot", True),
                ):
                    event = NdrEvent(ndr_id=ndr_id, awb=awb)
                    db.add(event); db.flush()
                    db.add(Conversation(ndr_event_id=event.id, awb=awb, state="OPENED",
                                        mode=mode, opted_out=opted_out,
                                        created_at=now - timedelta(hours=2)))
                db.commit()
            scheduler = ConversationScheduler(factory, default_delay_minutes=30, now=lambda: now)
            assert await scheduler.tick() == {"reminders_sent": 0, "handed_off": 0}
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(Message)) == 0
                assert db.scalar(select(func.count()).select_from(Timeline).where(
                    Timeline.event_type == "reminder")) == 0
        finally:
            engine.dispose()

    asyncio.run(scenario())
