import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.metrics import calculate_metrics
from app.models import Conversation, Message, NdrEvent, Timeline


def test_pilot_metrics_include_contact_sla_rescue_rates_and_avoided_freight():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    start = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
    try:
        with factory() as db:
            rescued_event = NdrEvent(ndr_id="METRIC-1", awb="METRIC-AWB-1", occurred_at=start)
            rto_event = NdrEvent(ndr_id="METRIC-2", awb="METRIC-AWB-2", occurred_at=start)
            db.add_all([rescued_event, rto_event])
            db.flush()
            rescued_conversation = Conversation(
                ndr_event_id=rescued_event.id, awb=rescued_event.awb,
                created_at=start + timedelta(minutes=2),
                resolved_at=start + timedelta(minutes=55), rescued=True, state="WRITTEN",
                customer_confirmed=True)
            rto_conversation = Conversation(
                ndr_event_id=rto_event.id, awb=rto_event.awb,
                created_at=start + timedelta(minutes=3), state="WRITTEN")
            db.add_all([rescued_conversation, rto_conversation])
            db.flush()
            db.add(Message(conversation_id=rescued_conversation.id, direction="outbound",
                           body="Opening", created_at=start + timedelta(minutes=5)))
            db.add(Message(conversation_id=rescued_conversation.id, direction="inbound",
                           body="Yes", created_at=start + timedelta(minutes=7)))
            db.add(Timeline(conversation_id=rescued_conversation.id, event_type="tms_write",
                            details=json.dumps({"action": "reattempt", "status": "ok",
                                                "idempotency_key": "metric-key-1"}),
                            created_at=start + timedelta(minutes=10)))
            db.add(Timeline(conversation_id=rto_conversation.id, event_type="tms_write",
                            details=json.dumps({"action": "rto", "status": "ok",
                                                "idempotency_key": "metric-key-2"}),
                            created_at=start + timedelta(minutes=10)))
            db.add(Timeline(conversation_id=rto_conversation.id, event_type="takeover",
                            created_at=start + timedelta(minutes=11)))
            db.commit()
            metrics = calculate_metrics(db)

        assert metrics["total_ndrs"] == 2
        assert metrics["contacted"] == 1
        assert metrics["replied"] == 1 and metrics["reply_rate_percent"] == 100.0
        assert metrics["contacted_within_30_minutes"] == 1
        assert metrics["contacted_within_30_percent"] == 50.0
        assert metrics["reattempts_attempted"] == 1
        assert metrics["reattempt_success_percent"] == 100.0
        assert metrics["reattempt_delivery_success_percent"] is None
        assert metrics["reattempt_delivery_outcomes_recorded"] == 0
        assert metrics["rto_confirmed"] == 1 and metrics["rto_rate_percent"] == 50.0
        assert metrics["median_time_to_resolve_minutes"] == 55.0
        assert metrics["estimated_rto_freight_avoided_inr"] == 175.0
        assert metrics["estimated_cost_per_rescued_inr"] == 12.0
        assert metrics["estimated_cost_over_target"] is True
        assert metrics["human_takeovers"] == 1 and metrics["human_takeover_rate_percent"] == 100.0
        assert metrics["wrong_write_count"] == 1
        assert metrics["wrong_write_rate_percent"] == 50.0
    finally:
        engine.dispose()
