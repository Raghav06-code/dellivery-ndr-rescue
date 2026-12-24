"""Small operational metrics for the ops dashboard."""
import json
from statistics import median
from datetime import timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Conversation, Message, NdrEvent, Timeline, Writeback

# A simple planning estimate for outbound contact and rescue work, in INR.
CONTACT_COST_INR = 4.0
RESCUE_COST_INR = 8.0
RTO_FREIGHT_MIDPOINT_INR = 175.0
CONTACT_SLA_MINUTES = 30.0
RTO_RATE_TARGET_PERCENT = 24.0
RTO_RATE_BASELINE_PERCENT = 31.0
REATTEMPT_SUCCESS_TARGET_PERCENT = 70.0
COST_TARGET_INR = 10.0


def _utc(value):
    """Make SQLite's naive datetimes comparable with timezone-aware records."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def calculate_metrics(db: Session) -> dict:
    """Calculate dashboard counts and a transparent estimated rescue cost."""
    total_ndrs = db.scalar(select(func.count(NdrEvent.id))) or 0
    contacted = db.scalar(select(func.count(func.distinct(Conversation.id))).where(
        Conversation.id.in_(select(Message.conversation_id).where(Message.direction == "outbound"))
    )) or 0
    resolved_rows = db.scalars(select(Conversation).where(Conversation.resolved_at.is_not(None))).all()
    rescued = sum(bool(row.rescued) for row in resolved_rows)
    durations = []
    for row in resolved_rows:
        if row.resolved_at is None:
            continue
        event = db.get(NdrEvent, row.ndr_event_id) if row.ndr_event_id else None
        started_at = event.occurred_at if event is not None else row.created_at
        if started_at:
            durations.append(max(0.0, (_utc(row.resolved_at) - _utc(started_at)).total_seconds() / 60))
    rto_confirmed = db.scalar(select(func.count(Writeback.id)).where(
        Writeback.action == "rto", Writeback.status == "ok")) or 0
    opted_out = db.scalar(select(func.count(Conversation.id)).where(Conversation.opted_out.is_(True))) or 0
    in_ops_queue = db.scalar(select(func.count(Conversation.id)).where(
        Conversation.state == "OPS_QUEUE")) or 0

    # Use the first outbound message and source NDR time to measure the contact SLA.
    contacted_within_sla = 0
    conversations = db.scalars(select(Conversation)).all()
    for conversation in conversations:
        event = db.get(NdrEvent, conversation.ndr_event_id) if conversation.ndr_event_id else None
        if event is None:
            continue
        first_outbound = db.scalar(select(Message).where(
            Message.conversation_id == conversation.id, Message.direction == "outbound"
        ).order_by(Message.created_at, Message.id).limit(1))
        if first_outbound and first_outbound.created_at:
            elapsed = (_utc(first_outbound.created_at) - _utc(event.occurred_at)).total_seconds() / 60
            if 0 <= elapsed <= CONTACT_SLA_MINUTES:
                contacted_within_sla += 1

    # TMS timeline rows keep writes tied to a conversation; writebacks fill in
    # statuses when the TMS client persisted a row without a conversation id.
    write_items = []
    seen_keys = set()
    for row in db.scalars(select(Timeline).where(Timeline.event_type == "tms_write")).all():
        try:
            item = json.loads(row.details or "{}")
        except (TypeError, ValueError):
            item = {}
        write_items.append(item)
        if item.get("idempotency_key"):
            seen_keys.add(item["idempotency_key"])
    for row in db.scalars(select(Writeback)).all():
        if row.idempotency_key not in seen_keys:
            write_items.append({"action": row.action, "status": row.status,
                                "idempotency_key": row.idempotency_key})
    reattempts = [item for item in write_items if item.get("action") == "reattempt"]
    reattempts_succeeded = sum(item.get("status") == "ok" for item in reattempts)
    rto_confirmed = sum(item.get("action") == "rto" and item.get("status") == "ok"
                        for item in write_items)
    estimated_total_cost = contacted * CONTACT_COST_INR + rescued * RESCUE_COST_INR
    estimated_cost_per_rescued = estimated_total_cost / rescued if rescued else None
    return {
        "total_ndrs": total_ndrs,
        "contacted": contacted,
        "contacted_within_30_minutes": contacted_within_sla,
        "contacted_within_30_percent": round(contacted_within_sla * 100 / total_ndrs, 1) if total_ndrs else 0.0,
        "resolved": len(resolved_rows),
        "rescued": rescued,
        "rescued_percent_contacted": round(rescued * 100 / contacted, 1) if contacted else 0.0,
        "rto_confirmed": rto_confirmed,
        "rto_rate_percent": round(rto_confirmed * 100 / total_ndrs, 1) if total_ndrs else 0.0,
        "rto_rate_baseline_percent": RTO_RATE_BASELINE_PERCENT,
        "rto_rate_target_percent": RTO_RATE_TARGET_PERCENT,
        "reattempts_attempted": len(reattempts),
        "reattempts_succeeded": reattempts_succeeded,
        "reattempt_success_percent": round(reattempts_succeeded * 100 / len(reattempts), 1) if reattempts else 0.0,
        "reattempt_success_target_percent": REATTEMPT_SUCCESS_TARGET_PERCENT,
        "opted_out": opted_out,
        "in_ops_queue": in_ops_queue,
        "median_time_to_resolve_minutes": round(median(durations), 1) if durations else None,
        "median_time_target_minutes": 120,
        "estimated_cost_per_rescued_inr": round(estimated_cost_per_rescued, 2) if estimated_cost_per_rescued is not None else None,
        "estimated_cost_target_inr": COST_TARGET_INR,
        "estimated_cost_over_target": estimated_cost_per_rescued > COST_TARGET_INR if estimated_cost_per_rescued is not None else None,
        "estimated_rto_freight_avoided_inr": round(rescued * RTO_FREIGHT_MIDPOINT_INR, 2),
        "rto_freight_low_inr": 150,
        "rto_freight_high_inr": 200,
    }
