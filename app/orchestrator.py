"""Compatibility entry point used by NDR ingestion to start the agent flow."""
from sqlalchemy.orm import sessionmaker

from .db import SessionLocal
from .models import Conversation, NdrEvent


async def send_opening_message(conversation_id: int, session_factory: sessionmaker = SessionLocal) -> str | None:
    """Trigger the agent state machine for a newly ingested NDR conversation."""
    with session_factory() as db:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None or conversation.ndr_event_id is None:
            return None
        event = db.get(NdrEvent, conversation.ndr_event_id)
    if event is None:
        return None
    from .agent.orchestrator import start_conversation
    replies = await start_conversation(event, session_factory=session_factory)
    return replies[0] if replies else None
