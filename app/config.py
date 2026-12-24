"""Validated application settings loaded from environment or .env."""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    tms_base_url: str = "http://localhost:9000"
    tms_api_key: str = ""
    database_url: str = "sqlite:///./ndr_rescue.db"
    llm_api_key: str = ""
    eval_mode: bool = False
    ops_user: str = "ops"
    ops_pass: str = "change-me"
    reminder_delay_minutes: int = 30
    reminder_delay_by_brand: dict[str, int] = {}
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
