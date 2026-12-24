import asyncio

from sqlalchemy import func, select
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.ingest import IngestPoller, ingest_event
from app.models import Conversation, Message, NdrEvent, Timeline


def make_session_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)


class FakeTMSClient:
    def __init__(self, events):
        self.events = events
        self.calls = 0

    async def list_open_ndrs(self):
        self.calls += 1
        for event in self.events:
            yield event


def test_poll_ingests_new_event_once_and_queues_opening_message():
    async def scenario():
        engine, factory = make_session_factory()
        attempted_at = "2026-12-24T04:00:00Z"
        event = {"ndr_id": "NDR-1", "awb": "AWB-1", "status": "open", "reason_code": "ADDRESS_ISSUE",
                 "brand": "Wakefit", "attempted_at": attempted_at,
                 "customer": {"name": "Sample Customer", "phone": "9876543212", "preferred_language": "ta"},
                 "address": {"line1": "Masked Address", "city": "Chennai", "pincode": "600001"},
                 "items": [{"name": "Sample Item"}]}
        tms = FakeTMSClient([event])
        current = [100.0]
        poller = IngestPoller(tms, session_factory=factory, monotonic=lambda: current[0])
        try:
            assert await poller.poll_now() == {"polled": True, "new_events": 1, "updated_events": 0}
            assert await poller.poll_now() == {"polled": False, "new_events": 0, "updated_events": 0}
            assert tms.calls == 1
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(NdrEvent)) == 1
                conversation = db.scalar(select(Conversation))
                assert conversation.state == "OPENED"
                assert conversation.language == "ta"
                assert db.scalar(select(NdrEvent)).occurred_at.isoformat().startswith("2026-12-24T04:00:00")
                timeline = db.scalar(select(Timeline).where(Timeline.conversation_id == conversation.id))
                assert timeline.event_type == "ndr_received"
                messages = list(db.scalars(select(Message).where(Message.conversation_id == conversation.id)))
                assert len(messages) == 2
                assert all(message.direction == "outbound" for message in messages)
                assert "Sample Item" in messages[0].body
                assert "Masked Address" not in messages[0].body
        finally:
            engine.dispose()

    asyncio.run(scenario())


def test_same_ndr_id_updates_event_without_duplicate_conversation():
    async def scenario():
        engine, factory = make_session_factory()
        event = {"ndr_id": "NDR-2", "awb": "AWB-2", "status": "open"}
        sent = []

        async def opening_sender(conversation_id, session_factory):
            sent.append(conversation_id)

        try:
            assert await ingest_event(event, session_factory=factory, opening_sender=opening_sender)
            updated = {**event, "status": "resolved"}
            assert not await ingest_event(updated, session_factory=factory, opening_sender=opening_sender)
            with factory() as db:
                assert db.scalar(select(func.count()).select_from(NdrEvent)) == 1
                assert db.scalar(select(func.count()).select_from(Conversation)) == 1
                assert db.scalar(select(NdrEvent)).status == "resolved"
                assert db.scalar(select(func.count()).select_from(Timeline)) == 1
            assert len(sent) == 1
        finally:
            engine.dispose()

    asyncio.run(scenario())


def test_poll_can_fetch_again_after_sixty_seconds():
    async def scenario():
        engine, factory = make_session_factory()
        current = [10.0]
        tms = FakeTMSClient([])
        poller = IngestPoller(tms, session_factory=factory, monotonic=lambda: current[0])
        try:
            assert (await poller.poll_now())["polled"] is True
            current[0] += 59
            assert (await poller.poll_now())["polled"] is False
            current[0] += 1
            assert (await poller.poll_now())["polled"] is True
            assert tms.calls == 2
        finally:
            engine.dispose()

    asyncio.run(scenario())
