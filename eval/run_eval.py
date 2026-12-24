"""Replay the supplied NDR conversations against a fake TMS and report outcomes."""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.agent.orchestrator import handle_message, start_conversation  # noqa: E402
from app.agent.parser import is_stop, resolve_date  # noqa: E402
from app.agent.scheduler import ConversationScheduler  # noqa: E402
from app.db import Base  # noqa: E402
from app.models import Conversation, Message  # noqa: E402
from app.tms_client import TMSClient  # noqa: E402

DATA_FILE = ROOT / "data" / "sample_conversations.jsonl"
RESULT_FILE = ROOT / "eval" / "results.md"
IST = ZoneInfo("Asia/Kolkata")

# Pricing assumption for a paid Flash-class equivalent, even though this evaluator
# uses a local mocked LLM: $0.10 / 1M input tokens and $0.40 / 1M output tokens.
# USD/INR is fixed at ₹83 solely for this estimate. Tokens use chars/4 for input
# and 24 output tokens for the small structured JSON response.
INPUT_USD_PER_MILLION = 0.10
OUTPUT_USD_PER_MILLION = 0.40
ASSUMED_INR_PER_USD = 83.0
ESTIMATED_OUTPUT_TOKENS_PER_CALL = 24


class FakeTMS:
    """In-memory TMS that records writes and always services valid pincodes."""

    def __init__(self):
        self.calls: list[dict[str, Any]] = []

    async def check_pincode(self, pin: str) -> dict:
        self.calls.append({"action": "pincode_check", "pincode": pin})
        return {"serviceable": True}

    async def _write(self, action: str, awb: str, **payload):
        self.calls.append({"action": action, "awb": awb, **payload})
        return {"ok": True}

    async def reattempt(self, awb, date, slot, note):
        return await self._write("reattempt", awb, date=date, slot=slot, note=note)

    async def update_address(self, awb, line1, landmark, city, pincode):
        return await self._write("address_update", awb, line1=line1, landmark=landmark,
                                 city=city, pincode=pincode)

    async def set_prepaid(self, awb):
        return await self._write("prepaid", awb)

    async def mark_rto(self, awb, reason):
        return await self._write("rto", awb, reason=reason)

    async def opt_out(self, awb):
        return await self._write("opt_out", awb)


class LiveSandboxTMS:
    """Narrow adapter around TMSClient for explicitly requested live sandbox runs."""

    def __init__(self, client: TMSClient):
        self.client = client
        self.calls: list[dict[str, Any]] = []

    async def create_ndr(self, record: dict) -> dict:
        result = await self.client.request("POST", "/v1/sandbox/ndr", payload={})
        value = result
        for _ in range(4):
            if isinstance(value, dict):
                nested = next((value[key] for key in ("ndr", "data", "item")
                               if isinstance(value.get(key), dict)), None)
                if nested is not None:
                    value = nested
                    continue
            break
        if not isinstance(value, dict) or not value.get("awb"):
            raise RuntimeError("Sandbox response did not include an AWB")
        event = dict(value)
        event.setdefault("ndr_id", event.get("id", f"eval-{event['awb']}"))
        event.update({"reason_code": record["reason_code"], "brand": record.get("brand", ""),
                      "city": record.get("city", ""), "item_name": "evaluation item",
                      "preferred_language": record.get("language")})
        return event

    async def check_pincode(self, pin):
        return await self.client.check_pincode(pin)

    async def reattempt(self, awb, day, slot, note):
        self.calls.append({"action": "reattempt", "awb": awb, "date": day, "slot": slot, "note": note})
        return await self.client.reattempt(awb, day, slot, note)

    async def update_address(self, awb, line1, landmark, city, pincode):
        self.calls.append({"action": "address_update", "awb": awb, "line1": line1,
                           "landmark": landmark, "city": city, "pincode": pincode})
        return await self.client.update_address(awb, line1, landmark, city, pincode)

    async def set_prepaid(self, awb):
        self.calls.append({"action": "prepaid", "awb": awb})
        return await self.client.set_prepaid(awb)

    async def mark_rto(self, awb, reason):
        self.calls.append({"action": "rto", "awb": awb, "reason": reason})
        return await self.client.mark_rto(awb, reason)

    async def opt_out(self, awb):
        self.calls.append({"action": "opt_out", "awb": awb})
        return await self.client.opt_out(awb)


def _read_records() -> list[dict]:
    if not DATA_FILE.exists():
        raise FileNotFoundError(f"Sample dataset not found: {DATA_FILE}")
    return [json.loads(line) for line in DATA_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]


def _norm(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _close_enough(actual: str, expected: str) -> bool:
    return _norm(expected) in _norm(actual) or _norm(actual) in _norm(expected)


def _llm_counter(counter: dict) :
    async def fake_llm(prompt: str):
        counter["calls"] += 1
        input_tokens = math.ceil(len(prompt) / 4)
        counter["input_tokens"] += input_tokens
        counter["output_tokens"] += ESTIMATED_OUTPUT_TOKENS_PER_CALL
        return {"intent": "unknown", "day_offset": None, "slot": None,
                "pincode": None, "landmark": None, "line1": None}
    return fake_llm


async def _evaluate_one(record: dict, *, live_tms: LiveSandboxTMS | None,
                        token_usage: dict) -> dict:
    engine = None
    if live_tms is None:
        from sqlalchemy import create_engine
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        tms = FakeTMS()
    else:
        # A unique in-memory conversation store is still used; TMS writes go to sandbox.
        from sqlalchemy import create_engine
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        tms = live_tms

    result = {"id": record.get("conversation_id", "?"), "language": record.get("language", "en"),
              "expected": record["gold"]["action"], "passed": False, "reason": ""}
    case_calls_start = len(tms.calls)
    customer_replies: list[list[str]] = []
    try:
        event = {
            "ndr_id": f"eval-{record.get('conversation_id', 'case')}",
            "awb": f"EVAL-{record.get('conversation_id', 'case')}" if live_tms is None else "",
            "reason_code": record["reason_code"], "city": record.get("city"),
            "preferred_language": record.get("language"), "brand": record.get("brand", "Evaluation"),
            "item_name": "evaluation item",
        }
        if live_tms is not None:
            event = await live_tms.create_ndr(record)
        await start_conversation(event, session_factory=factory)
        with factory() as db:
            conversation = db.scalar(select(Conversation).where(Conversation.awb == event["awb"]))
            conversation_id = conversation.id
            awb = conversation.awb
            created_at = conversation.created_at

        llm_parser = _llm_counter(token_usage)
        for turn in record.get("customer_turns", []):
            replies = await handle_message(conversation_id, turn, session_factory=factory,
                                           tms_client=tms, llm_parser=llm_parser)
            customer_replies.append(replies)

        gold = record["gold"]
        action = gold["action"]
        calls = tms.calls[case_calls_start:]
        writes = [call for call in calls if call.get("action") != "pincode_check"]
        last_inbound_stop = next((index for index, turn in enumerate(record.get("customer_turns", []))
                                  if is_stop(turn)), None)

        if action == "no_reply":
            with factory() as db:
                conversation = db.get(Conversation, conversation_id)
                start_time = conversation.created_at
                delay_scheduler = ConversationScheduler(factory, now=lambda: datetime.now(timezone.utc))
                delay = delay_scheduler._delay_for(db, conversation)
            if start_time.tzinfo is None:
                start_time = start_time.replace(tzinfo=timezone.utc)
            clock = [start_time + timedelta(minutes=delay)]
            scheduler = ConversationScheduler(factory, now=lambda: clock[0])
            first = await scheduler.tick()
            clock[0] += timedelta(minutes=delay)
            second = await scheduler.tick()
            with factory() as db:
                conversation = db.get(Conversation, conversation_id)
                reminder_count = sum(item.event_type == "reminder" for item in conversation.timeline)
                passed = (first["reminders_sent"] == 1 and second["handed_off"] == 1
                          and reminder_count == 1 and conversation.state == "OPS_QUEUE")
            result["reason"] = "one reminder then OPS_QUEUE" if passed else "reminder/handoff sequence mismatch"
            result["passed"] = passed
            return result

        if action in {"reattempt", "address_update", "prepaid", "rto"}:
            actual_action = "address_update" if action == "address_update" else action
            action_calls = [call for call in writes if call.get("action") == actual_action]
            passed = len(action_calls) == 1 and len(writes) == 1
            if passed and action == "reattempt":
                call = action_calls[0]
                today = datetime.now(IST).date()
                expected_date = resolve_date(gold["day_offset"], gold["slot"], today)
                actual_date = date.fromisoformat(str(call["date"]))
                passed = (expected_date is not None and actual_date == date.fromisoformat(expected_date["date"])
                          and call["slot"] == gold["slot"])
                result["reason"] = f"expected offset={gold['day_offset']} slot={gold['slot']}; got {call['date']} {call['slot']}"
            elif passed and action == "address_update":
                call = action_calls[0]
                expected_pin = gold.get("pincode")
                bad_pin = gold.get("must_reject_pincode")
                passed = (_close_enough(call.get("line1", ""), gold.get("line1", ""))
                          and _close_enough(call.get("landmark", ""), gold.get("landmark", ""))
                          and str(call.get("pincode")) == str(expected_pin)
                          and (not bad_pin or str(call.get("pincode")) != str(bad_pin)))
                result["reason"] = "address fields and rejected pincode" if passed else "address mismatch or rejected pincode was written"
            else:
                result["reason"] = f"expected one {action} write, found {[call.get('action') for call in writes]}"
            result["passed"] = passed
            return result

        if action == "opt_out":
            stop_index = last_inbound_stop
            after_stop = customer_replies[stop_index:] if stop_index is not None else []
            passed = len([call for call in writes if call.get("action") == "opt_out"]) == 1
            passed = passed and len(writes) == 1 and bool(after_stop) and len(after_stop[0]) == 1
            passed = passed and all(not replies for replies in after_stop[1:])
            result["reason"] = "opt-out once; no later agent reply" if passed else "opt-out behavior mismatch"
            result["passed"] = passed
            return result

        outbound_text = " ".join(reply for group in customer_replies for reply in group).casefold()
        if action == "close_politely":
            passed = not writes and any(term in outbound_text for term in ("operations", "ऑपरेशन्स", "செயல்பாட்டுக்"))
            result["reason"] = "polite close with operations offer and no write" if passed else "close response missing or write occurred"
        elif action == "no_promise":
            passed = not writes and any(term in outbound_text for term in (
                "cannot offer", "cannot provide", "வழங்க முடியாது", "नहीं दे सकता", "nahi kar sakta"))
            result["reason"] = "refusal template and no write" if passed else "no-promise response missing or write occurred"
        elif action == "redirect":
            passed = not writes and any(term in outbound_text for term in ("delivery", "डिलीवरी", "விநியோக", "deliver"))
            result["reason"] = "redirected to delivery and no write" if passed else "redirect behavior mismatch"
        else:
            passed = False
            result["reason"] = "unsupported gold action"
        result["passed"] = passed
        return result
    except Exception as exc:
        result["reason"] = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        if engine is not None:
            engine.dispose()


def _summarize(results: list[dict]) -> tuple[str, dict]:
    passed = sum(result["passed"] for result in results)
    by_language: dict[str, list[dict]] = defaultdict(list)
    by_action: dict[str, list[dict]] = defaultdict(list)
    for result in results:
        by_language[result["language"]].append(result)
        by_action[result["expected"]].append(result)
    lines = ["# Evaluation results", "", f"Overall outcome accuracy: **{passed}/{len(results)} ({100 * passed / max(1, len(results)):.1f}%)**", "",
             "## Accuracy by language", "", "| Language | Passed | Total | Accuracy |", "|---|---:|---:|---:|"]
    for language in sorted(by_language):
        group = by_language[language]
        count = sum(item["passed"] for item in group)
        lines.append(f"| {language} | {count} | {len(group)} | {100 * count / len(group):.1f}% |")
    lines += ["", "## Accuracy by action", "", "| Action | Passed | Total | Accuracy |", "|---|---:|---:|---:|"]
    for action in sorted(by_action):
        group = by_action[action]
        count = sum(item["passed"] for item in group)
        lines.append(f"| {action} | {count} | {len(group)} | {100 * count / len(group):.1f}% |")
    failures = [result for result in results if not result["passed"]]
    lines += ["", "## Failures", ""]
    if failures:
        lines += [f"- **{item['id']}** ({item['language']}, {item['expected']}): {item['reason']}" for item in failures]
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n", {"passed": passed, "failures": failures}


async def _run(args) -> int:
    if args.live and not args.key:
        raise SystemExit("--live requires --key with the TMS sandbox API key")
    records = _read_records()
    token_usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
    live_clients: list[TMSClient] = []
    live_tms = None
    if args.live:
        from app.config import settings
        client = TMSClient(settings.tms_base_url, args.key)
        live_clients.append(client)
        live_tms = LiveSandboxTMS(client)
    results = []
    try:
        for index, record in enumerate(records, start=1):
            result = await _evaluate_one(record, live_tms=live_tms, token_usage=token_usage)
            results.append(result)
            if args.progress:
                print(f"[{index}/{len(records)}] {result['id']}: {'PASS' if result['passed'] else 'FAIL'}")
    finally:
        for client in live_clients:
            await client.aclose()

    report, summary = _summarize(results)
    total_tokens = token_usage["input_tokens"] + token_usage["output_tokens"]
    usd_cost = (token_usage["input_tokens"] * INPUT_USD_PER_MILLION
                + token_usage["output_tokens"] * OUTPUT_USD_PER_MILLION) / 1_000_000
    inr_cost = usd_cost * ASSUMED_INR_PER_USD
    rescued_count = sum(result["passed"] and result["expected"] in {"reattempt", "address_update", "prepaid"}
                        for result in results)
    per_rescue = inr_cost / rescued_count if rescued_count else 0
    cost_lines = ["", "## LLM usage and estimated cost", "",
                  f"- LLM fallback calls: {token_usage['calls']}",
                  f"- Estimated input tokens: {token_usage['input_tokens']}",
                  f"- Estimated output tokens: {token_usage['output_tokens']}",
                  f"- Total estimated tokens: {total_tokens}",
                  f"- Assumption: paid Flash-class equivalent at ${INPUT_USD_PER_MILLION:.2f}/1M input and ${OUTPUT_USD_PER_MILLION:.2f}/1M output tokens; fixed conversion ₹{ASSUMED_INR_PER_USD:.0f}/USD.",
                  "- Input tokens are estimated as ceil(prompt characters / 4); output is budgeted as 24 JSON tokens per call. The mock is local and incurs no charge.",
                  f"- Estimated total LLM cost: ₹{inr_cost:.6f}",
                  f"- Rescued shipments: {rescued_count}",
                  f"- Estimated LLM cost per rescued shipment: **₹{per_rescue:.6f}**"]
    report += "\n".join(cost_lines) + "\n"
    RESULT_FILE.write_text(report, encoding="utf-8")
    print(report)
    print(f"Wrote {RESULT_FILE}")
    return 0 if summary["passed"] / max(1, len(results)) >= 0.95 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="write through TMS sandbox for every sample record")
    parser.add_argument("--key", help="sandbox TMS API key; required with --live")
    parser.add_argument("--progress", action="store_true", help="print a line as each record completes")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
