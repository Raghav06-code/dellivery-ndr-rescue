"""SQLAlchemy engine, session factory, and request-scoped sessions."""
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings


class Base(DeclarativeBase):
    pass


connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_conversation_columns(target_engine=engine) -> None:
    """Add newer nullable/defaulted chat fields to an existing development DB."""
    existing = {column["name"] for column in inspect(target_engine).get_columns("conversations")}
    additions = {
        "mode": "VARCHAR(16) NOT NULL DEFAULT 'bot'",
        "rescued": "BOOLEAN NOT NULL DEFAULT FALSE",
        "ops_flagged": "BOOLEAN NOT NULL DEFAULT FALSE",
        "current_question": "TEXT",
        "resolved_at": "TIMESTAMP",
        "tms_api_key": "TEXT",
        "reminder_sent_at": "TIMESTAMP",
    }
    with target_engine.begin() as connection:
        for name, sql_type in additions.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE conversations ADD COLUMN {name} {sql_type}"))
