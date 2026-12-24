import asyncio
import json
import logging

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent.orchestrator import handle_message, start_conversation
from app.brands import get_brand_config
from app.db import Base
from app.main import install_pii_log_filter
from app.models import Conversation, Message


class FakeTMS:
    def __init__(self, serviceable=False):
        self.serviceable = serviceable
        self.pincode_checks = []
        self.writes = []

    async def check_pincode(self, pin):
        self.pincode_checks.append(pin)
        return {"serviceable": self.serviceable}

    async def update_address(self, *args):
        self.writes.append(("address", args))
        return {"ok": True}

    async def reattempt(self, *args):
        self.writes.append(("reattempt", args))
        return {"ok": True}

    async def set_prepaid(self, *args):
        self.writes.append(("prepaid", args))
        return {"ok": True}

    async def mark_rto(self, *args):
        self.writes.append(("rto", args))
        return {"ok": True}


def _factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False)


def test_brand_config_controls_offers_and_blocks_disallowed_prepaid():
    async def scenario():
        engine, factory = _factory()
        tms = FakeTMS()
        async def llm_empty(_body):
            return {"intent": "unknown", "day_offset": None, "slot": None,
                    "pincode": None, "landmark": None, "line1": None}
        try:
            config = get_brand_config("FormalCo")
            assert config["tone"] == "formal" and "prepaid" not in config["allowed_actions"]
            replies = await start_conversation({"ndr_id": "BRAND-1", "awb": "AWB-BRAND-1",
                                                "reason_code": "COD_NOT_READY", "brand": "FormalCo",
                                                "preferred_language": "ta"}, session_factory=factory)
            assert "Greetings from FormalCo" in replies[0]
            assert "prepaid" not in replies[1].lower() and "online" not in replies[1].lower()
            with factory() as db:
                cid = db.scalar(select(Conversation.id).where(Conversation.awb == "AWB-BRAND-1"))
            follow_up = await handle_message(cid, "online payment", session_factory=factory,
                                             tms_client=tms, llm_parser=llm_empty)
            assert follow_up and "online" not in follow_up[0].lower()
            assert all(action != "prepaid" for action, _ in tms.writes)
        finally:
            engine.dispose()
    asyncio.run(scenario())


def test_address_flow_checks_tms_pincode_and_localizes_not_serviceable_reply():
    async def scenario():
        engine, factory = _factory()
        tms = FakeTMS(serviceable=False)
        try:
            await start_conversation({"ndr_id": "PIN-1", "awb": "AWB-PIN-1", "reason_code": "ADDRESS_ISSUE",
                                     "brand": "Acme", "city": "Chennai"}, session_factory=factory)
            with factory() as db:
                cid = db.scalar(select(Conversation.id).where(Conversation.awb == "AWB-PIN-1"))
            reply = await handle_message(cid,
                "Flat 302, Green Park, SBI ATM அருகில், பின்கோடு 600001", session_factory=factory,
                tms_client=tms, llm_parser=lambda text: None)
            assert tms.pincode_checks == ["600001"]
            assert reply and "சேவை" in reply[0]
            assert not tms.writes
        finally:
            engine.dispose()
    asyncio.run(scenario())


def test_log_filter_and_llm_prompt_mask_customer_pii(caplog):
    install_pii_log_filter()
    async def scenario():
        engine, factory = _factory()
        tms = FakeTMS()
        llm_bodies = []
        async def mock_llm_request_body(body):
            llm_bodies.append(body)
            return {"intent": "unknown", "day_offset": None, "slot": None,
                    "pincode": None, "landmark": None, "line1": None}
        try:
            await start_conversation({"ndr_id": "PII-1", "awb": "AWB-PII-1",
                                     "reason_code": "CUSTOMER_NOT_REACHABLE",
                                     "customer_name": "Priya Rao", "customer_address": "22 Rose Avenue, Pune"},
                                    session_factory=factory)
            with factory() as db:
                cid = db.scalar(select(Conversation.id).where(Conversation.awb == "AWB-PII-1"))
            message = "Delivery help: Priya Rao, call 9876543210, 22 Rose Avenue, Pune"
            await handle_message(cid, message, session_factory=factory, tms_client=tms,
                                 llm_parser=mock_llm_request_body)
            assert llm_bodies
            prompt = llm_bodies[0]
            for raw in ("Priya Rao", "9876543210", "22 Rose Avenue", "Pune"):
                assert raw not in prompt

            logging.getLogger("privacy-test").warning(
                "customer phone=%s; Name: %s; Address: %s", "9876543210", "Priya Rao", "22 Rose Avenue, Pune")
            assert "9876543210" not in caplog.text
            assert "Priya Rao" not in caplog.text
            assert "22 Rose Avenue" not in caplog.text
        finally:
            engine.dispose()
    asyncio.run(scenario())
