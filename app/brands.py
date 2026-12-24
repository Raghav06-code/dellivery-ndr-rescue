"""Read and validate the simple per-brand JSON configuration."""
import json
from pathlib import Path

from .agent.language import SUPPORTED_LANGUAGES

BRANDS_FILE = Path(__file__).resolve().parent.parent / "brands.json"
DEFAULT_CONFIG = {
    "tone": "friendly",
    "allowed_actions": ["reattempt", "address_update", "prepaid", "rto"],
    "languages": ["en", "hinglish", "hi", "ta"],
    "reminder_delay_minutes": 30,
}
ALLOWED_ACTIONS = {"reattempt", "address_update", "prepaid", "rto"}


def load_brands() -> dict:
    """Load the file each time so an ops config edit is picked up without restart."""
    try:
        data = json.loads(BRANDS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    default = _clean_config(data.get("default", {})) if isinstance(data, dict) else dict(DEFAULT_CONFIG)
    brands = data.get("brands", {}) if isinstance(data, dict) else {}
    return {"default": default, "brands": {
        str(name): _clean_config(config) for name, config in brands.items()
    }}


def _clean_config(config: dict) -> dict:
    value = {**DEFAULT_CONFIG, **(config if isinstance(config, dict) else {})}
    value["tone"] = value["tone"] if value["tone"] in {"friendly", "formal"} else "friendly"
    value["allowed_actions"] = [action for action in value["allowed_actions"] if action in ALLOWED_ACTIONS]
    languages = [lang for lang in value["languages"] if lang in SUPPORTED_LANGUAGES]
    value["languages"] = languages or ["en"]
    try:
        value["reminder_delay_minutes"] = max(1, int(value["reminder_delay_minutes"]))
    except (TypeError, ValueError):
        value["reminder_delay_minutes"] = DEFAULT_CONFIG["reminder_delay_minutes"]
    return value


def get_brand_config(brand: str | None) -> dict:
    """Return a copy of the named brand config or the default config."""
    data = load_brands()
    return dict(data["brands"].get(str(brand or ""), data["default"]))
