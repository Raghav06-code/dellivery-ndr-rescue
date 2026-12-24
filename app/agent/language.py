"""Language selection using script, Hinglish keywords, and NDR city defaults."""
import re

SUPPORTED_LANGUAGES = {"en", "hinglish", "hi", "ta"}
HINGLISH_KEYWORDS = (
    "haan", "nahi", "kal", "parso", "subah", "shaam", "dopahar", "theek",
    "sahi", "paas", "galat", "kyun", "kar", "hai", "ghar", "bhej",
)
_CITY_LANGUAGES = {
    "chennai": "ta", "coimbatore": "ta",
    "patna": "hi", "lucknow": "hi",
}


def detect(text: str, fallback: str = "en") -> str:
    """Detect Tamil/Devanagari scripts or Hinglish terms, else use fallback."""
    text = str(text or "")
    if any("\u0b80" <= char <= "\u0bff" for char in text):
        return "ta"
    if any("\u0900" <= char <= "\u097f" for char in text):
        return "hi"
    latin = text.casefold()
    for keyword in HINGLISH_KEYWORDS:
        if re.search(rf"(?<![a-z]){re.escape(keyword)}(?![a-z])", latin):
            return "hinglish"
    return fallback if fallback in SUPPORTED_LANGUAGES else "en"


def initial_language(preferred_language: str | None = None, city: str | None = None) -> str:
    """Use the explicit preference, then the supported city defaults, then English."""
    preferred = (preferred_language or "").casefold()
    if preferred in SUPPORTED_LANGUAGES:
        return preferred
    return _CITY_LANGUAGES.get((city or "").strip().casefold(), "en")
