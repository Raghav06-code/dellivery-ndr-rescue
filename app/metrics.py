"""Small operational metrics for the ops dashboard."""
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Conversation, Message, NdrEvent, Writeback

# A simple planning estimate for outbound contact and rescue work, in INR.
CONTACT_COST_INR = 4.0
RESCUE_COST_INR = 8.0


def calculate_metrics(db: Session) -> dict:
    """Calculate dashboard counts and a transparent estimated rescue cost."""
    total_ndrs = db.scalar(select(func.count(NdrEvent.id))) or 0
    contacted = db.scalar(select(func.count(func.distinct(Conversation.id))).where(
        Conversation.id.in_(select(Message.conversation_id).where(Message.direction == "outbound"))
    )) or 0
    resolved_rows = db.scalars(select(Conversation).where(Conversation.resolved_at.is_not(None))).all()
    rescued = sum(bool(row.rescued) for row in resolved_rows)
    durations = [max(0.0, (row.resolved_at - row.created_at).total_seconds() / 60)
                 for row in resolved_rows if row.resolved_at and row.created_at]
    rto_confirmed = db.scalar(select(func.count(Writeback.id)).where(
        Writeback.action == "rto", Writeback.status == "ok")) or 0
    opted_out = db.scalar(select(func.count(Conversation.id)).where(Conversation.opted_out.is_(True))) or 0
    in_ops_queue = db.scalar(select(func.count(Conversation.id)).where(
        Conversation.state == "OPS_QUEUE")) or 0
    estimated_total_cost = contacted * CONTACT_COST_INR + rescued * RESCUE_COST_INR
    return {
        "total_ndrs": total_ndrs,
        "contacted": contacted,
        "resolved": len(resolved_rows),
        "rescued": rescued,
        "rescued_percent_contacted": round(rescued * 100 / contacted, 1) if contacted else 0.0,
        "rto_confirmed": rto_confirmed,
        "opted_out": opted_out,
        "in_ops_queue": in_ops_queue,
        "median_time_to_resolve_minutes": round(median(durations), 1) if durations else None,
        "estimated_cost_per_rescued_inr": round(estimated_total_cost / rescued, 2) if rescued else None,
    }
