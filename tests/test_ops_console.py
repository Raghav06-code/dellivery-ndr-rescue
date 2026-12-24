import json
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.main import create_app
from app.models import Conversation, Message, NdrEvent, Timeline


class QuietTMS:
    def __init__(self, base_url, api_key):
        pass

    async def list_open_ndrs(self):
        if False:
            yield {}

    async def aclose(self):
        pass


def _setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    app = create_app(tms_client_factory=QuietTMS, session_factory=factory)
    return app, engine, factory


def test_console_requires_basic_auth_and_lists_masked_conversations():
    app, engine, factory = _setup()
    try:
        with factory() as db:
            event = NdrEvent(ndr_id="OPS-NDR-1", awb="AWB-OPS-1", reason_code="ADDRESS_ISSUE",
                             details=json.dumps({"brand": "Acme",
                                                 "customer": {"phone": "+91 9876543212"}}))
            db.add(event)
            db.flush()
            conversation = Conversation(ndr_event_id=event.id, awb=event.awb, state="OPENED",
                                        language="en", created_at=datetime.now(timezone.utc) - timedelta(minutes=4))
            db.add(conversation)
            db.flush()
            db.add(Message(conversation_id=conversation.id, direction="outbound", body="Can we help?"))
            db.commit()
        with TestClient(app) as client:
            assert client.get("/ops").status_code == 401
            assert client.get("/api/metrics").status_code == 401
            response = client.get("/ops", auth=("ops", "change-me"))
            assert response.status_code == 200 and "NDR rescue console" in response.text
            assert client.get("/ops/app.js", auth=("ops", "change-me")).status_code == 200
            listed = client.get("/api/ops/conversations", auth=("ops", "change-me")).json()["conversations"][0]
            assert listed["phone"] == "••••••••12"
            assert listed["brand"] == "Acme" and listed["reason"] == "ADDRESS_ISSUE"
            metrics = client.get("/api/metrics", auth=("ops", "change-me")).json()
            assert metrics["total_ndrs"] == 1 and metrics["contacted"] == 1
            cid = listed["id"]
            assert client.post(f"/api/ops/conversations/{cid}/takeover", auth=("ops", "change-me")).json()["mode"] == "human"
            sent = client.post(f"/api/ops/conversations/{cid}/messages", auth=("ops", "change-me"),
                               json={"text": "I can check the delivery."})
            assert sent.status_code == 200
            with factory() as db:
                assert db.scalar(select(Conversation).where(Conversation.id == cid)).mode == "human"
                assert db.scalar(select(Message).where(Message.conversation_id == cid,
                                                       Message.direction == "ops")) is not None
                assert db.scalar(select(Timeline.event_type).where(Timeline.conversation_id == cid,
                                                                   Timeline.event_type == "takeover")) == "takeover"
            detail = client.get(f"/api/ops/conversations/{cid}", auth=("ops", "change-me")).json()
            assert detail["messages"][-1]["sender"] == "ops"
            assert detail["timeline"]
            assert client.post(f"/api/ops/conversations/{cid}/handback", auth=("ops", "change-me")).json()["mode"] == "bot"
    finally:
        engine.dispose()
