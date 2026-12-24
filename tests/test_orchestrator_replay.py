import asyncio
import json
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent.orchestrator import handle_message, start_conversation
from app.db import Base
from app.models import Conversation, Message, NdrEvent, Timeline


class FakeTMS:
    def __init__(self):
        self.writes = {}
        self.optouts = {}

    async def check_pincode(self, pin):
        return {"serviceable": True}

    async def _write(self, name, awb, *args):
        self.writes[awb] = self.writes.get(awb, []) + [name]
        return {"ok": True}

    async def reattempt(self, awb, date, slot, note): return await self._write("reattempt", awb, date, slot, note)
    async def update_address(self, awb, line1, landmark, city, pincode): return await self._write("address", awb, line1, landmark, city, pincode)
    async def set_prepaid(self, awb): return await self._write("prepaid", awb)
    async def mark_rto(self, awb, reason): return await self._write("rto", awb, reason)

    async def opt_out(self, awb):
        self.optouts[awb] = self.optouts.get(awb, 0) + 1
        return {"ok": True}


def _sample_cases():
    root = Path(__file__).resolve().parents[1]
    sample_file = next(root.glob("*/sample_conversations.jsonl"))
    wanted = {f"CONV{i:03}" for i in (1, 2, 4, 5, 6, 7, 8, 9, 10, 11,
                                      13, 14, 15, 17, 18, 19, 20, 21, 24, 26)}
    cases = [json.loads(line) for line in sample_file.read_text(encoding="utf-8").splitlines()]
    return [case for case in cases if case["conversation_id"] in wanted]


def test_twenty_sample_conversations_replay_with_fake_tms():
    async def scenario():
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        tms = FakeTMS()
        cases = _sample_cases()
        assert len(cases) == 20
        try:
            for case in cases:
                awb = f"AWB-{case['conversation_id']}"
                ndr = {
                    "ndr_id": case["conversation_id"], "awb": awb,
                    "reason_code": case["reason_code"], "city": case["city"],
                    "preferred_language": case["language"], "brand": case["brand"],
                    "item_name": "sample item",
                }
                replies = await start_conversation(ndr, session_factory=factory)
                assert len(replies) == 2
                with factory() as db:
                    conversation = db.scalar(select(Conversation).where(Conversation.awb == awb))
                    conversation_id = conversation.id
                for customer_text in case["customer_turns"]:
                    await handle_message(conversation_id, customer_text,
                                         session_factory=factory, tms_client=tms,
                                         llm_parser=_llm_not_expected)

                gold_action = case["gold"]["action"]
                expected_write = {
                    "reattempt": "reattempt", "address_update": "address",
                    "prepaid": "prepaid", "rto": "rto",
                }.get(gold_action)
                actual = tms.writes.get(awb, [])
                if expected_write:
                    assert actual == [expected_write], case["conversation_id"]
                    await handle_message(conversation_id, "yes", session_factory=factory,
                                         tms_client=tms, llm_parser=_llm_not_expected)
                    assert tms.writes.get(awb, []) == [expected_write], case["conversation_id"]
                elif gold_action == "opt_out":
                    assert tms.optouts.get(awb, 0) == 1
                elif case["conversation_id"] != "CONV009":
                    assert actual == [] and tms.optouts.get(awb, 0) == 0, case["conversation_id"]

            with factory() as db:
                assert db.scalar(select(func.count()).select_from(NdrEvent)) == 20
                assert db.scalar(select(func.count()).select_from(Conversation)) == 20
                assert db.scalar(select(func.count()).select_from(Timeline)) >= 40
                for conversation in db.scalars(select(Conversation)):
                    assert len(tms.writes.get(conversation.awb, [])) <= 1
                    assert tms.optouts.get(conversation.awb, 0) <= 1
            # Address messages are stored masked, including the customer's pincode.
            with factory() as db:
                stored = list(db.scalars(select(Message.body).where(Message.direction == "inbound")))
                assert all("560038" not in body and "226010" not in body for body in stored)
        finally:
            engine.dispose()

    asyncio.run(scenario())


def test_llm_fallback_receives_masked_text_only_when_rules_extract_nothing():
    async def scenario():
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        tms = FakeTMS()
        received = []

        async def fake_llm(masked_text):
            received.append(masked_text)
            return {"intent": "reattempt", "day_offset": 1, "slot": "morning",
                    "pincode": None, "landmark": None, "line1": None}

        try:
            await start_conversation({"ndr_id": "LLM-1", "awb": "AWB-LLM", "reason_code": "CUSTOMER_NOT_REACHABLE"},
                                     session_factory=factory)
            with factory() as db:
                conversation_id = db.scalar(select(Conversation).where(Conversation.awb == "AWB-LLM")).id
            reply = await handle_message(
                conversation_id,
                "Delivery timing? My name is Priya and my address is Flat 12 MG Road; call 9876543210",
                session_factory=factory, tms_client=tms, llm_parser=fake_llm,
            )
            assert received and "Priya" not in received[0]
            assert "MG Road" not in received[0] and "9876543210" not in received[0]
            assert reply and "2026-" in reply[0]

            async def failing_llm(masked_text):
                raise RuntimeError("offline")

            await start_conversation({"ndr_id": "LLM-2", "awb": "AWB-LLM-2", "reason_code": "CUSTOMER_NOT_REACHABLE"},
                                     session_factory=factory)
            with factory() as db:
                second_id = db.scalar(select(Conversation).where(Conversation.awb == "AWB-LLM-2")).id
            clarification = await handle_message(second_id, "Delivery timing?", session_factory=factory,
                                                 tms_client=tms, llm_parser=failing_llm)
            assert clarification
        finally:
            engine.dispose()

    asyncio.run(scenario())


def test_confirmation_no_returns_to_collection_and_yes_writes_once():
    async def scenario():
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        tms = FakeTMS()
        try:
            await start_conversation({"ndr_id": "NO-1", "awb": "AWB-NO", "reason_code": "CUSTOMER_NOT_REACHABLE"},
                                     session_factory=factory)
            with factory() as db:
                conversation_id = db.scalar(select(Conversation).where(Conversation.awb == "AWB-NO")).id
            await handle_message(conversation_id, "tomorrow morning", session_factory=factory,
                                 tms_client=tms, llm_parser=_llm_not_expected)
            assert tms.writes == {}
            no_reply = await handle_message(conversation_id, "No", session_factory=factory,
                                            tms_client=tms, llm_parser=_llm_not_expected)
            assert no_reply and tms.writes == {}
            with factory() as db:
                assert db.get(Conversation, conversation_id).state == "COLLECTING"
            await handle_message(conversation_id, "day after tomorrow evening", session_factory=factory,
                                 tms_client=tms, llm_parser=_llm_not_expected)
            await handle_message(conversation_id, "Yes, correct", session_factory=factory,
                                 tms_client=tms, llm_parser=_llm_not_expected)
            assert tms.writes["AWB-NO"] == ["reattempt"]
        finally:
            engine.dispose()

    asyncio.run(scenario())


def test_address_invalid_five_digit_pin_keeps_parts_for_pin_only_correction():
    async def scenario():
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        tms = FakeTMS()
        try:
            await start_conversation({"ndr_id": "ADDR-1", "awb": "AWB-ADDR", "reason_code": "ADDRESS_ISSUE",
                                      "city": "Pune"}, session_factory=factory)
            with factory() as db:
                conversation_id = db.scalar(select(Conversation).where(Conversation.awb == "AWB-ADDR")).id
            bad = await handle_message(
                conversation_id,
                "Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102",
                session_factory=factory, tms_client=tms, llm_parser=_llm_not_expected,
            )
            assert bad and tms.writes == {}
            corrected = await handle_message(conversation_id, "Sorry, 411021 hai", session_factory=factory,
                                             tms_client=tms, llm_parser=_llm_not_expected)
            assert corrected and tms.writes == {}
            await handle_message(conversation_id, "Haan sahi hai", session_factory=factory,
                                 tms_client=tms, llm_parser=_llm_not_expected)
            assert tms.writes["AWB-ADDR"] == ["address"]
        finally:
            engine.dispose()

    asyncio.run(scenario())


async def _llm_not_expected(masked_text):
    raise AssertionError(f"Rules should handle this sample phrase: {masked_text}")
