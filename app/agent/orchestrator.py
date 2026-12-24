"""Confirmation-first conversation state machine for NDR rescue."""
import json
import hashlib
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from . import address, llm, language, parser, templates
from ..brands import get_brand_config
from ..config import settings
from ..db import SessionLocal
from ..models import Conversation, Message, NdrEvent, Timeline
from ..safety import mask_pii, no_promise_guard
from ..tms_client import TMSClient


def _json(value: dict[str, Any] | None) -> str | None:
    return json.dumps(value, ensure_ascii=False, sort_keys=True) if value is not None else None


def _write_idempotency_key(awb: str, action: str, payload: dict[str, Any]) -> str:
    normalized = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(f"{awb}|{action}|{normalized}".encode("utf-8")).hexdigest()


def _details(ndr: NdrEvent | dict[str, Any] | None) -> dict[str, Any]:
    if isinstance(ndr, dict):
        nested = ndr.get("details")
        if isinstance(nested, dict):
            data = {**ndr, **nested}
        else:
            data = dict(ndr)
    elif ndr is not None and ndr.details:
        try:
            data = json.loads(ndr.details)
        except (TypeError, ValueError):
            data = {}
    else:
        data = {}

    # The sandbox feed nests profile fields, while eval records use flat fields.
    customer = data.get("customer") if isinstance(data.get("customer"), dict) else {}
    address_data = data.get("address") if isinstance(data.get("address"), dict) else {}
    items = data.get("items") if isinstance(data.get("items"), list) else []
    item = items[0] if items and isinstance(items[0], dict) else {}
    for field, value in (
        ("customer_name", customer.get("name")),
        ("customer_phone", customer.get("phone")),
        ("preferred_language", customer.get("preferred_language")),
        ("city", address_data.get("city")),
        ("line1", address_data.get("line1")),
        ("pincode", address_data.get("pincode")),
        ("item_name", item.get("name")),
    ):
        if not data.get(field) and value:
            data[field] = value
    if not data.get("customer_address"):
        address_parts = [address_data.get(key) for key in ("line1", "city", "pincode") if address_data.get(key)]
        if address_parts:
            data["customer_address"] = ", ".join(str(part) for part in address_parts)
    return data


def _reason(ndr: NdrEvent | None, details: dict[str, Any]) -> str:
    return (ndr.reason_code if ndr and ndr.reason_code else
            str(details.get("reason_code", "CUSTOMER_NOT_REACHABLE")))


def _question_for(reason: str, lang: str, allowed_actions: list[str] | None = None) -> str:
    allowed = (allowed_actions if allowed_actions is not None
               else ["reattempt", "address_update", "prepaid", "rto"])
    if reason == "ADDRESS_ISSUE" and "address_update" in allowed:
        return templates.ask_address_parts(lang)
    if reason == "COD_NOT_READY" and "prepaid" in allowed and "reattempt" in allowed:
        return templates.ask_cod_action(lang)
    if reason == "CUSTOMER_NOT_REACHABLE" or reason == "FUTURE_DELIVERY_REQUESTED":
        if "reattempt" in allowed:
            return templates.ask_slot(lang)
    if reason == "ADDRESS_ISSUE" and "address_update" in allowed:
        return templates.ask_address_parts(lang)
    if reason == "COD_NOT_READY" and "prepaid" in allowed:
        return templates.confirm_prepaid(lang)
    if reason == "COD_NOT_READY" and "reattempt" in allowed:
        return templates.ask_slot(lang)
    relevant = allowed
    if reason == "ADDRESS_ISSUE":
        relevant = [action for action in allowed if action != "address_update"]
    if reason == "CUSTOMER_REFUSED":
        relevant = [action for action in allowed if action in {"rto", "reattempt"}]
    return templates.offer_allowed_actions(lang, relevant)


def _append_reply(db, conversation: Conversation, reply: str, event_type: str = "reply_sent") -> None:
    # The exact refusal template is the only approved text that mentions banned terms.
    reply = no_promise_guard(
        reply, allow_refusal_template=(reply == templates.no_promise_reply(conversation.language))
    )
    db.add(Message(conversation_id=conversation.id, direction="outbound", body=reply))
    db.add(Timeline(conversation_id=conversation.id, event_type=event_type))


def _append_inbound(db, conversation: Conversation, text: str, *,
                    customer_name: str | None = None, customer_address: str | None = None) -> str:
    parsed_address = address.extract_address_parts(text)
    safe_text = str(text or "")
    for value in parsed_address.values():
        if value:
            safe_text = mask_pii(safe_text, address=str(value))
    safe_text = mask_pii(safe_text, name=customer_name, address=customer_address)
    db.add(Message(conversation_id=conversation.id, direction="inbound", body=safe_text))
    db.add(Timeline(conversation_id=conversation.id, event_type="customer_message_received",
                    details=safe_text))
    return safe_text


_tms_clients: dict[str, TMSClient] = {}


def _get_tms_client(api_key: str | None) -> TMSClient:
    # Keys remain server-side, and TMSClient shares its limiter by API key.
    key = api_key or settings.tms_api_key
    if key not in _tms_clients:
        _tms_clients[key] = TMSClient(settings.tms_base_url, key)
    return _tms_clients[key]


async def start_conversation(ndr: NdrEvent | dict[str, Any], *,
                             session_factory: sessionmaker = SessionLocal,
                             tms_api_key: str | None = None) -> list[str]:
    """Create or find a conversation and return its opening message and first question."""
    data = _details(ndr)
    with session_factory() as db:
        if isinstance(ndr, NdrEvent):
            event = db.get(NdrEvent, ndr.id) if ndr.id else None
        else:
            ndr_id = str(data.get("ndr_id", data.get("id", "")))
            event = db.scalar(select(NdrEvent).where(NdrEvent.ndr_id == ndr_id)) if ndr_id else None
            if event is None:
                awb = str(data.get("awb", data.get("shipment_awb", ""))).strip()
                if not awb:
                    raise ValueError("NDR event must include awb")
                ndr_id = ndr_id or f"local-{awb}"
                event = NdrEvent(ndr_id=ndr_id, awb=awb,
                                 reason_code=data.get("reason_code"),
                                 details=json.dumps(data, ensure_ascii=False, default=str))
                db.add(event)
                db.flush()
        if event is None:
            raise ValueError("NDR event was not found")
        conversation = db.scalar(select(Conversation).where(Conversation.ndr_event_id == event.id))
        if conversation is None:
            event_data = _details(event) or data
            lang = language.initial_language(event_data.get("preferred_language", event_data.get("language")),
                                             event_data.get("city"))
            conversation = Conversation(ndr_event_id=event.id, awb=event.awb, language=lang,
                                        tms_api_key=(tms_api_key if tms_api_key is not None
                                                     else settings.tms_api_key),
                                        state="NEW", status="open")
            db.add(conversation)
            db.flush()
        else:
            event_data = _details(event) or data
            lang = conversation.language
            if tms_api_key is not None:
                conversation.tms_api_key = tms_api_key
            elif conversation.tms_api_key is None:
                conversation.tms_api_key = settings.tms_api_key

        existing = db.scalar(select(Message.id).where(
            Message.conversation_id == conversation.id, Message.direction == "outbound"
        ))
        if existing is not None:
            db.commit()
            return []

        reason = _reason(event, event_data)
        brand = str(event_data.get("brand") or "Delivery team")
        brand_config = get_brand_config(brand)
        allowed_actions = brand_config["allowed_actions"]
        item_name = str(event_data.get("item_name", event_data.get("item", "item")))
        if lang not in brand_config["languages"]:
            lang = brand_config["languages"][0]
            conversation.language = lang
        replies = [templates.opening(lang, reason, brand, item_name, brand_config["tone"])]
        question = _question_for(reason, lang, allowed_actions)
        replies.append(question)
        conversation.state = "OPENED"
        conversation.current_question = question
        for reply in replies:
            _append_reply(db, conversation, reply, "opening_message" if reply == replies[0] else "question_asked")
        db.add(Timeline(conversation_id=conversation.id, event_type="conversation_started"))
        db.commit()
        return replies


def _serviceable(result: Any) -> bool:
    if isinstance(result, dict):
        if "serviceable" in result:
            return bool(result["serviceable"])
        if "is_serviceable" in result:
            return bool(result["is_serviceable"])
        return any(_serviceable(value) for value in result.values() if isinstance(value, dict))
    return False


async def _llm_fields(text: str, llm_parser: Callable) -> dict[str, Any] | None:
    """Use only masked text when rules did not extract a structured value."""
    try:
        result = llm_parser(mask_pii(text))
        if hasattr(result, "__await__"):
            result = await result
        if not isinstance(result, dict):
            return None
        required = {"intent", "day_offset", "slot", "pincode", "landmark", "line1"}
        if not required.issubset(result):
            return None
        return result
    except Exception:
        return None


async def _write_confirmed(conversation: Conversation, action: str, payload: dict[str, Any],
                           db, tms_client) -> str:
    """Reserve the write once before calling TMS; never send a second write."""
    if conversation.write_started:
        return templates.write_failed(conversation.language)
    conversation.customer_confirmed = True
    conversation.write_started = True
    conversation.pending_action = action
    conversation.pending_payload = _json(payload)
    conversation.state = "WRITING"
    tms_action = "payment-mode" if action == "payment-mode" else action
    key = _write_idempotency_key(conversation.awb, tms_action, payload)
    write_event = Timeline(conversation_id=conversation.id, event_type="tms_write",
                           details=json.dumps({"action": tms_action, "status": "pending",
                                               "idempotency_key": key}))
    db.add(write_event)
    db.commit()

    try:
        if action == "reattempt":
            await tms_client.reattempt(conversation.awb, payload["date"], payload["slot"], payload["note"])
            done = templates.done_reattempt(conversation.language, payload["date"], payload["slot"])
        elif action == "address":
            await tms_client.update_address(conversation.awb, payload["line1"], payload["landmark"],
                                            payload["city"], payload["pincode"])
            done = templates.done_address(conversation.language)
        elif action == "payment-mode":
            await tms_client.set_prepaid(conversation.awb)
            done = templates.done_prepaid(conversation.language)
        elif action == "rto":
            await tms_client.mark_rto(conversation.awb, payload["reason"])
            done = templates.done_rto(conversation.language)
        else:
            raise ValueError("Unknown confirmed write action")
    except Exception:
        conversation.state = "WRITE_FAILED"
        conversation.ops_flagged = True
        write_event.details = json.dumps({"action": tms_action, "status": "failed",
                                          "idempotency_key": key})
        return templates.write_failed(conversation.language)

    conversation.state = "WRITTEN"
    conversation.status = "resolved"
    conversation.resolved_at = datetime.now(timezone.utc)
    conversation.rescued = action in {"reattempt", "address", "payment-mode"}
    conversation.pending_action = None
    write_event.details = json.dumps({"action": tms_action, "status": "ok",
                                      "idempotency_key": key})
    return done


async def handle_message(conversation_id: int, text: str, *,
                         session_factory: sessionmaker = SessionLocal,
                         tms_client=None,
                         llm_parser: Callable = llm.parse_with_llm) -> list[str]:
    """Process one customer message according to the NDR state machine."""
    with session_factory() as db:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            raise ValueError("Conversation not found")
        tms_client = tms_client or _get_tms_client(conversation.tms_api_key)
        event = db.get(NdrEvent, conversation.ndr_event_id) if conversation.ndr_event_id else None
        event_data = _details(event)
        reason = _reason(event, event_data)
        brand = str(event_data.get("brand") or "Delivery team")
        brand_config = get_brand_config(brand)
        allowed_actions = brand_config["allowed_actions"]
        detected_language = language.detect(text, conversation.language)
        if detected_language not in brand_config["languages"]:
            detected_language = (conversation.language if conversation.language in brand_config["languages"]
                                 else brand_config["languages"][0])
        conversation.language = detected_language
        customer_name = event_data.get("customer_name", event_data.get("name"))
        customer_address = event_data.get("customer_address", event_data.get("address"))
        _append_inbound(db, conversation, text,
                        customer_name=str(customer_name) if customer_name else None,
                        customer_address=str(customer_address) if customer_address else None)

        # Keep known profile values out of the fallback prompt even when a customer
        # repeats an unlabelled name or address that generic masking cannot identify.
        raw_llm_parser = llm_parser

        def privacy_safe_llm_parser(masked_text):
            safe_text = mask_pii(masked_text,
                                 name=str(customer_name) if customer_name else None,
                                 address=str(customer_address) if customer_address else None)
            return raw_llm_parser(safe_text)

        llm_parser = privacy_safe_llm_parser

        if conversation.mode == "human" or conversation.opted_out:
            db.commit()
            return []

        # A customer reply stops both reminder and handoff timers.
        if conversation.state in {"OPENED", "REMINDED"}:
            conversation.state = "COLLECTING"

        reply: str | None = None
        if parser.is_stop(text):
            # Commit the closed flag first, so no later message can trigger another reply.
            conversation.opted_out = True
            conversation.state = "CLOSED_OPT_OUT"
            conversation.status = "closed"
            conversation.write_started = True
            optout_key = _write_idempotency_key(conversation.awb, "opt-out", {})
            optout_event = Timeline(conversation_id=conversation.id, event_type="opt_out",
                                    details=json.dumps({"status": "pending",
                                                        "idempotency_key": optout_key}))
            db.add(optout_event)
            db.commit()
            optout_status = "ok"
            try:
                await tms_client.opt_out(conversation.awb)
            except Exception:
                optout_status = "failed"
            with session_factory() as update_db:
                conversation = update_db.get(Conversation, conversation_id)
                saved_optout = update_db.get(Timeline, optout_event.id)
                saved_optout.details = json.dumps({"status": optout_status,
                                                   "idempotency_key": optout_key})
                reply = templates.optout_confirm(conversation.language)
                _append_reply(update_db, conversation, reply)
                update_db.commit()
            return [reply]

        if parser.is_abusive(text):
            conversation.state = "CLOSED_ABUSE"
            conversation.status = "closed"
            conversation.ops_flagged = True
            conversation.mode = "human"
            db.add(Timeline(conversation_id=conversation.id, event_type="takeover",
                            details=json.dumps({"reason": "abusive_customer_message"})))
            reply = templates.abuse_close(conversation.language)
        elif parser.is_discount_request(text):
            reply = templates.no_promise_reply(conversation.language)
        elif parser.is_off_topic(text):
            question = conversation.current_question or _question_for(reason, conversation.language)
            reply = templates.off_topic_redirect(conversation.language)
            _append_reply(db, conversation, reply)
            _append_reply(db, conversation, question, "question_repeated")
            conversation.current_question = question
            db.commit()
            return [reply, question]
        elif conversation.state == "WRITTEN":
            reply = templates.off_topic_redirect(conversation.language)
        elif conversation.state == "CONFIRMING" and {
            "reattempt": "reattempt", "address": "address_update",
            "payment-mode": "prepaid", "rto": "rto",
        }.get(conversation.pending_action) not in allowed_actions:
            conversation.pending_action = None
            conversation.pending_payload = None
            conversation.state = "COLLECTING"
            reply = templates.offer_allowed_actions(conversation.language, allowed_actions, brand_config["tone"])
            conversation.current_question = reply
        else:
            if conversation.state == "CONFIRMING":
                if parser.is_confirm_no(text):
                    conversation.state = "COLLECTING"
                    conversation.pending_action = None
                    question = _question_for(reason, conversation.language, allowed_actions)
                    conversation.current_question = question
                    reply = question
                elif parser.is_confirm_yes(text):
                    pending = json.loads(conversation.pending_payload or "{}")
                    if conversation.pending_action == "address":
                        city = str(event_data.get("city", ""))
                        pending["city"] = city
                    reply = await _write_confirmed(conversation, conversation.pending_action or "", pending, db, tms_client)
                else:
                    reply = conversation.current_question or _question_for(reason, conversation.language, allowed_actions)
            elif parser.wants_prepaid(text) and "prepaid" in allowed_actions:
                conversation.pending_action = "payment-mode"
                conversation.pending_payload = _json({"mode": "prepaid"})
                conversation.state = "CONFIRMING"
                reply = templates.confirm_prepaid(conversation.language)
                conversation.current_question = reply
            elif parser.refuses_order(text) and "rto" in allowed_actions:
                conversation.pending_action = "rto"
                conversation.pending_payload = _json({"reason": "CUSTOMER_REFUSED"})
                conversation.state = "CONFIRMING"
                reply = templates.confirm_rto(conversation.language)
                conversation.current_question = reply
            elif (parser.parse_day_offset(text) is not None or parser.parse_slot(text) is not None) and "reattempt" in allowed_actions:
                reply = await _collect_reattempt(conversation, text, db, tms_client, llm_parser, reason)
            elif reason == "ADDRESS_ISSUE" and "address_update" in allowed_actions:
                reply = await _collect_address(conversation, text, event_data, db, tms_client, llm_parser)
            elif reason == "COD_NOT_READY" and ("prepaid" in allowed_actions or "reattempt" in allowed_actions):
                reply = await _collect_cod(conversation, text, db, tms_client, llm_parser, allowed_actions)
            elif reason == "CUSTOMER_REFUSED" and ("rto" in allowed_actions or "reattempt" in allowed_actions):
                reply = await _collect_refused(conversation, text, db, tms_client, llm_parser, reason,
                                               allowed_actions)
            elif (reason in {"CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"}
                  and "reattempt" in allowed_actions):
                reply = await _collect_reattempt(conversation, text, db, tms_client, llm_parser, reason)
            else:
                reply = templates.offer_allowed_actions(conversation.language, allowed_actions, brand_config["tone"])
                conversation.current_question = reply

        if reply:
            _append_reply(db, conversation, reply)
        db.commit()
        return [reply] if reply else []


async def _collect_reattempt(conversation, text, db, tms_client, llm_parser, reason) -> str:
    old = json.loads(conversation.pending_payload or "{}")
    day_offset = parser.parse_day_offset(text)
    slot = parser.parse_slot(text)
    if day_offset is not None:
        old["day_offset"] = day_offset
    if slot is not None:
        old["slot"] = slot
    if day_offset is None and slot is None and not parser.is_confirm_yes(text) and not parser.is_confirm_no(text):
        parsed = await _llm_fields(text, llm_parser)
        if parsed:
            if isinstance(parsed.get("day_offset"), int):
                old["day_offset"] = parsed["day_offset"]
            if parsed.get("slot") in {"morning", "afternoon", "evening"}:
                old["slot"] = parsed["slot"]
    conversation.pending_payload = _json(old)
    if old.get("day_offset") is None or old.get("slot") is None:
        question = templates.ask_slot(conversation.language)
        conversation.current_question = question
        return question
    resolved = parser.resolve_date(old["day_offset"], old["slot"])
    if not resolved:
        old.pop("day_offset", None)
        old.pop("slot", None)
        conversation.pending_payload = _json(old)
        question = templates.ask_slot(conversation.language)
        conversation.current_question = question
        return question
    payload = {"date": resolved["date"], "slot": resolved["slot"], "note": reason}
    conversation.pending_action = "reattempt"
    conversation.pending_payload = _json(payload)
    conversation.state = "CONFIRMING"
    question = templates.confirm_reattempt(conversation.language, payload["date"], payload["slot"])
    conversation.current_question = question
    return question


async def _collect_cod(conversation, text, db, tms_client, llm_parser,
                       allowed_actions: list[str] | None = None) -> str:
    if allowed_actions is None:
        allowed_actions = ["reattempt", "address_update", "prepaid", "rto"]
    if parser.wants_prepaid(text) and "prepaid" in allowed_actions:
        conversation.pending_action = "payment-mode"
        conversation.pending_payload = _json({"mode": "prepaid"})
        conversation.state = "CONFIRMING"
        question = templates.confirm_prepaid(conversation.language)
        conversation.current_question = question
        return question
    if parser.parse_day_offset(text) is not None or parser.parse_slot(text) is not None:
        return await _collect_reattempt(conversation, text, db, tms_client, llm_parser, "COD_NOT_READY")
    parsed = None if parser.is_confirm_yes(text) or parser.is_confirm_no(text) else await _llm_fields(text, llm_parser)
    if parsed and str(parsed.get("intent", "")).casefold() in {"prepaid", "payment", "online_payment"}:
        conversation.pending_action = "payment-mode"
        conversation.pending_payload = _json({"mode": "prepaid"})
        conversation.state = "CONFIRMING"
        question = templates.confirm_prepaid(conversation.language)
        conversation.current_question = question
        return question
    if parsed and (parsed.get("day_offset") is not None or parsed.get("slot")) and "reattempt" in allowed_actions:
        return await _collect_reattempt(conversation, text, db, tms_client, llm_parser, "COD_NOT_READY")
    question = (templates.ask_cod_action(conversation.language)
                if "prepaid" in allowed_actions and "reattempt" in allowed_actions
                else templates.offer_allowed_actions(conversation.language, allowed_actions))
    conversation.current_question = question
    return question


async def _collect_refused(conversation, text, db, tms_client, llm_parser, reason,
                           allowed_actions: list[str] | None = None) -> str:
    if allowed_actions is None:
        allowed_actions = ["reattempt", "address_update", "prepaid", "rto"]
    if parser.refuses_order(text) and "rto" in allowed_actions:
        conversation.pending_action = "rto"
        conversation.pending_payload = _json({"reason": "CUSTOMER_REFUSED"})
        conversation.state = "CONFIRMING"
        question = templates.confirm_rto(conversation.language)
        conversation.current_question = question
        return question
    if (parser.parse_day_offset(text) is not None or parser.parse_slot(text) is not None) and "reattempt" in allowed_actions:
        return await _collect_reattempt(conversation, text, db, tms_client, llm_parser, reason)
    parsed = None if parser.is_confirm_yes(text) or parser.is_confirm_no(text) else await _llm_fields(text, llm_parser)
    if (parsed and "rto" in allowed_actions
            and str(parsed.get("intent", "")).casefold() in {"refuse", "rto", "cancel", "return"}):
        conversation.pending_action = "rto"
        conversation.pending_payload = _json({"reason": "CUSTOMER_REFUSED"})
        conversation.state = "CONFIRMING"
        question = templates.confirm_rto(conversation.language)
        conversation.current_question = question
        return question
    if parsed and (parsed.get("day_offset") is not None or parsed.get("slot")) and "reattempt" in allowed_actions:
        return await _collect_reattempt(conversation, text, db, tms_client, llm_parser, reason)
    question = (templates.ask_rto_or_delivery(conversation.language)
                if "rto" in allowed_actions and "reattempt" in allowed_actions
                else templates.offer_allowed_actions(conversation.language, allowed_actions))
    conversation.current_question = question
    return question


async def _collect_address(conversation, text, event_data, db, tms_client, llm_parser) -> str:
    old = json.loads(conversation.pending_payload or "{}")
    found = address.extract_address_parts(text)
    for key in ("line1", "landmark"):
        if found.get(key):
            old[key] = str(found[key]).strip()
    if found["pincode"] and len(found["pincode"]) == 5:
        old.pop("pincode", None)
        conversation.pending_payload = _json(old)
        question = templates.bad_pincode(conversation.language)
        conversation.current_question = question
        return question
    has_rules = any(found.values())
    if not has_rules and not parser.is_confirm_yes(text) and not parser.is_confirm_no(text):
        parsed = await _llm_fields(text, llm_parser)
        if parsed:
            found = {key: parsed.get(key) for key in ("line1", "landmark", "pincode")}
    for key in ("line1", "landmark"):
        if found.get(key):
            old[key] = str(found[key]).strip()
    if found.get("pincode"):
        pin = str(found["pincode"])
        if len(pin) != 6:
            old.pop("pincode", None)
            conversation.pending_payload = _json(old)
            question = templates.bad_pincode(conversation.language)
            conversation.current_question = question
            return question
        try:
            serviceability = await tms_client.check_pincode(pin)
        except Exception:
            serviceability = None
        if not _serviceable(serviceability):
            old.pop("pincode", None)
            conversation.pending_payload = _json(old)
            question = templates.pincode_not_serviceable(conversation.language)
            conversation.current_question = question
            return question
        old["pincode"] = pin

    conversation.pending_payload = _json(old)
    if not all(old.get(key) for key in ("line1", "landmark", "pincode")):
        question = templates.ask_address_parts(conversation.language)
        conversation.current_question = question
        return question
    payload = {"line1": old["line1"], "landmark": old["landmark"],
               "city": str(event_data.get("city", "")), "pincode": old["pincode"]}
    conversation.pending_action = "address"
    conversation.pending_payload = _json(payload)
    conversation.state = "CONFIRMING"
    question = templates.confirm_address(conversation.language)
    conversation.current_question = question
    return question
