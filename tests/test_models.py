from app.models import Conversation, Message, NdrEvent, Timeline, Writeback


def test_all_requested_tables_are_defined():
    assert {NdrEvent.__tablename__, Conversation.__tablename__, Message.__tablename__,
            Timeline.__tablename__, Writeback.__tablename__} == {
                "ndr_events", "conversations", "messages", "timeline", "writebacks"
            }


def test_writeback_idempotency_key_is_unique():
    constraints = {constraint.name for constraint in Writeback.__table__.constraints}
    assert "uq_writebacks_idempotency_key" in constraints
