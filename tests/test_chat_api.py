from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.main import create_app
from app.models import Conversation, Message


class FakeTMS:
    def __init__(self, api_key):
        self.api_key = api_key
        self.calls = []

    async def list_open_ndrs(self):
        if False:
            yield {}

    async def get_ndr_by_awb(self, awb):
        self.calls.append(("get_ndr", awb, self.api_key))
        reason = "ADDRESS_ISSUE" if awb.endswith("2") else "CUSTOMER_NOT_REACHABLE"
        return {"ndr_id": f"NDR-{awb}", "awb": awb, "reason_code": reason, "city": "Pune",
                "brand": "Acme", "item_name": "shirt"}

    async def check_pincode(self, pin):
        self.calls.append(("check_pincode", pin, self.api_key))
        return {"serviceable": True}

    async def reattempt(self, awb, date, slot, note):
        self.calls.append(("reattempt", awb, self.api_key))
        return {"ok": True}

    async def update_address(self, awb, line1, landmark, city, pincode):
        self.calls.append(("address", awb, city, self.api_key))
        return {"ok": True}

    async def set_prepaid(self, awb):
        self.calls.append(("prepaid", awb, self.api_key))
        return {"ok": True}

    async def mark_rto(self, awb, reason):
        self.calls.append(("rto", awb, self.api_key))
        return {"ok": True}

    async def opt_out(self, awb):
        self.calls.append(("optout", awb, self.api_key))
        return {"ok": True}

    async def aclose(self):
        pass


def _test_app(eval_mode=True):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    clients = []

    def make_tms(base_url, api_key):
        client = FakeTMS(api_key)
        clients.append(client)
        return client

    application = create_app(eval_mode=eval_mode, tms_client_factory=make_tms, session_factory=factory)
    return application, engine, factory, clients


def test_eval_hooks_create_chat_and_complete_confirmed_tms_write():
    application, engine, factory, clients = _test_app()
    try:
        with TestClient(application) as client:
            response = client.post("/api/eval/conversations", json={"awb": "AWB-1", "tms_api_key": "key-one"})
            assert response.status_code == 200
            created = response.json()
            conversation_id = created["conversation_id"]
            assert created["messages"] and all(set(item) == {"text"} for item in created["messages"])
            assert "key-one" not in response.text

            with factory() as db:
                conversation = db.get(Conversation, conversation_id)
                assert conversation.tms_api_key == "key-one"

            page = client.get(f"/chat/{conversation_id}")
            assert page.status_code == 200 and "typing" in page.text and "d9fdd3" in page.text
            history = client.get(f"/api/conversations/{conversation_id}/messages").json()
            assert len(history["messages"]) == 2

            staged = client.post(f"/api/eval/conversations/{conversation_id}/messages",
                                 json={"text": "tomorrow morning"})
            assert staged.status_code == 200
            assert staged.json()["messages"]
            assert not any(call[0] == "reattempt" for instance in clients for call in instance.calls)

            complete = client.post(f"/api/eval/conversations/{conversation_id}/messages",
                                   json={"text": "yes"})
            assert complete.status_code == 200
            assert complete.json()["messages"]
            assert any(call[0] == "reattempt" and call[-1] == "key-one"
                       for instance in clients for call in instance.calls)
            timeline = client.get("/api/shipments/AWB-1/timeline").json()["events"]
            types = [event["type"] for event in timeline]
            assert "ndr_received" in types and "message_sent" in types and "message_received" in types
            write = next(event for event in timeline if event["type"] == "tms_write")
            assert write["status"] == "ok" and write["idempotency_key"]
    finally:
        engine.dispose()


def test_each_conversation_uses_its_own_key_for_pincode_and_address_write():
    application, engine, factory, clients = _test_app()
    try:
        with TestClient(application) as client:
            created = client.post("/api/eval/conversations", json={"awb": "AWB-2", "tms_api_key": "key-two"}).json()
            cid = created["conversation_id"]
            proposed = client.post(f"/api/eval/conversations/{cid}/messages",
                                   json={"text": "Flat 302, Green Park, SBI ATM ke paas, pincode 411021"})
            assert proposed.status_code == 200
            completed = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "haan sahi hai"})
            assert completed.status_code == 200
            calls = [call for instance in clients for call in instance.calls]
            assert ("check_pincode", "411021", "key-two") in calls
            assert any(call[0] == "address" and call[-1] == "key-two" for call in calls)
    finally:
        engine.dispose()


def test_eval_routes_are_absent_when_eval_mode_is_false():
    application, engine, _, _ = _test_app(eval_mode=False)
    try:
        paths = {route.path for route in application.routes}
        assert "/api/eval/conversations" not in paths
        assert "/api/eval/conversations/{conversation_id}/messages" not in paths
        assert "/api/conversations/{conversation_id}/messages" in paths
    finally:
        engine.dispose()


def test_eval_create_rejects_blank_awb_and_api_key_before_tms_call():
    application, engine, _, clients = _test_app()
    try:
        with TestClient(application) as client:
            missing_awb = client.post("/api/eval/conversations",
                                      json={"awb": "", "tms_api_key": "k"})
            assert missing_awb.status_code == 422
            assert missing_awb.json()["detail"] == "awb is required"

            missing_key = client.post("/api/eval/conversations",
                                      json={"awb": "DLV1", "tms_api_key": ""})
            assert missing_key.status_code == 422
            assert missing_key.json()["detail"] == "tms_api_key is required"
            # TestClient startup creates one idle TMS client for the poller; invalid
            # eval input must not create a request client or call its TMS methods.
            assert len(clients) == 1
            assert clients[0].calls == []
    finally:
        engine.dispose()


def test_admin_tick_route_runs_one_scheduler_cycle():
    application, engine, _, _ = _test_app(eval_mode=False)
    try:
        with TestClient(application) as client:
            response = client.post("/api/admin/tick", auth=("ops", "change-me"))
            assert response.status_code == 200
            assert response.json() == {"reminders_sent": 0, "handed_off": 0}
    finally:
        engine.dispose()
