from app.db import Base, SessionLocal, engine
from app import models


def test_database_metadata_contains_project_tables():
    assert {"ndr_events", "conversations", "messages", "timeline", "writebacks"}.issubset(
        Base.metadata.tables
    )
