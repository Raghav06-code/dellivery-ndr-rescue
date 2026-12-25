"""Pure multilingual rules for common delivery conversation intents."""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def _has_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    value = str(text or "").casefold()
    return any(re.search(rf"(?<!\w){re.escape(phrase.casefold())}(?!\w)", value) for phrase in phrases)


def is_stop(text: str) -> bool:
    value = str(text or "").strip().casefold()
    if _has_phrase(value, ("unsubscribe", "band karo", "रोको", "நிறுத்து")):
        return True
    if value in {"stop", "please stop", "stop please"}:
        return True
    return bool(re.search(r"\bstop\s+(?:sending|messaging|texting|contacting|calling)\b", value))


def is_confirm_yes(text: str) -> bool:
    return _has_phrase(text, ("yes", "correct", "haan", "sahi", "theek hai", "हाँ", "सही", "ஆம்", "சரி"))


def is_confirm_no(text: str) -> bool:
    return _has_phrase(text, (
        "no", "nope", "incorrect", "not correct", "nahi", "nahin", "galat", "नहीं", "गलत", "இல்லை", "சரி இல்லை",
    ))


_DAY_OFFSETS = (
    (2, ("day after tomorrow", "parso", "परसों", "நாளை மறுநாள்")),
    (1, ("tomorrow", "kal", "कल", "நாளை")),
    (0, ("today", "aaj", "आज", "இன்று")),
)
_WEEKDAYS = {
    0: ("monday", "mon", "somvar", "somvaar", "सोमवार", "திங்கள்"),
    1: ("tuesday", "tue", "mangalvar", "मंगलवार", "செவ்வாய்"),
    2: ("wednesday", "wed", "budhvar", "बुधवार", "புதன்"),
    3: ("thursday", "thu", "guruwar", "गुरुवार", "வியாழன்"),
    4: ("friday", "fri", "shukravar", "शुक्रवार", "வெள்ளி"),
    5: ("saturday", "sat", "shanivar", "शनिवार", "சனி"),
    6: ("sunday", "sun", "ravivar", "रविवार", "ஞாயிறு"),
}


def parse_day_offset(text: str, today: date | None = None) -> int | None:
    """Parse a relative day or weekday into days from today (IST by default)."""
    for offset, phrases in _DAY_OFFSETS:
        if _has_phrase(text, phrases):
            return offset
    base = today or datetime.now(IST).date()
    for weekday, names in _WEEKDAYS.items():
        if _has_phrase(text, names):
            return (weekday - base.weekday()) % 7
    return None


def parse_slot(text: str) -> str | None:
    """Return a delivery slot when a supported time-of-day phrase is present."""
    choices = (
        ("morning", ("morning", "subah", "सुबह", "காலை")),
        ("afternoon", ("afternoon", "dopahar", "दोपहर", "மதியம்")),
        ("evening", ("evening", "shaam", "शाम", "மாலை")),
    )
    return next((slot for slot, phrases in choices if _has_phrase(text, phrases)), None)


def find_pincode(text: str) -> str | None:
    """Find an isolated six-digit pin or five-digit candidate for rejection."""
    match = re.search(r"(?<!\d)(?:\d{6}|\d{5})(?!\d)", str(text or ""))
    return match.group(0) if match else None


def is_abusive(text: str) -> bool:
    return _has_phrase(text, (
        "idiot", "useless", "pagal", "bekaar", "बेकार", "परेशान मत करो", "பயனற்றவர்கள்", "தொல்லை செய்யாதீர்கள்",
        "go to hell", "worst company", "தரமற்ற நிறுவனம்", "மோசமான நிறுவனம்",
    ))


def is_discount_request(text: str) -> bool:
    return _has_phrase(text, (
        "discount", "refund", "cashback", "free", "chhut", "छूट", "தள்ளுபடி",
    ))


def wants_prepaid(text: str) -> bool:
    value = str(text or "").casefold()
    hindi_online = "\u0911\u0928\u0932\u093e\u0907\u0928"
    tamil_online = "\u0b86\u0ba9\u0bcd\u0bb2\u0bc8\u0ba9\u0bcd"
    tamil_online_in = "\u0b86\u0ba9\u0bcd\u0bb2\u0bc8\u0ba9\u0bbf\u0bb2\u0bcd"
    return _has_phrase(value, ("online", "upi", "link", "pay now", hindi_online)) or tamil_online in value or tamil_online_in in value


def refuses_order(text: str) -> bool:
    return _has_phrase(text, (
        "never ordered", "did not order", "didn't order", "cancel", "nahi chahiye",
        "don't want it anymore", "do not want it anymore", "return it", "send it back",
        "do not want this", "don't want this", "do not want the order", "don't want the order",
        "not interested", "do not want", "don't want", "cancel this", "cancel the order",
        "refuse", "refused", "return this", "nahi chahta", "nahi chahti", "nahi chahiye ye",
        "wapas bhej do", "wapas kar do", "नहीं चाहता", "नहीं चाहती", "वापस भेज दो",
        "वापस कर दो", "வேண்டாம்", "திருப்பி அனுப்புங்கள்", "வாங்க வேண்டாம்",
        "मैंने ऑर्डर नहीं किया", "मैंने यह ऑर्डर नहीं किया", "रद्द कीजिए", "रद्द करें",
        "नहीं चाहिए", "वापस ले जाइए", "நான் இதை ஆர்டர் செய்யவில்லை", "ரத்து செய்யுங்கள்", "வேண்டாம்",
    ))


_DELIVERY_CONTEXT = (
    "delivery", "deliver", "shipment", "order", "parcel", "package", "address", "pincode", "pin ",
    "courier", "come", "send", "tomorrow", "morning", "afternoon", "evening", "reattempt",
    "payment", "online", "upi", "pay", "stop", "unsubscribe", "yes", "correct", "no", "nope", "incorrect",
    "not correct", "haan", "nahi", "nahin", "galat", "cancel", "never ordered", "return", "want", "choose", "kal",
    "parso", "subah", "shaam", "dopahar", "theek", "sahi", "ghar", "bhej", "near", "landmark", "paas",
    "नहीं", "हाँ", "गलत",
    "भेज", "डिलीवरी", "ऑनलाइन", "ஆம்", "இல்லை", "நாளை", "அனுப்ப", "டெலிவரி",
    "ஆர்டர்", "ரத்து", "வேண்டாம்",
)


def is_off_topic(text: str) -> bool:
    """Treat messages without delivery, payment, or response context as off-topic."""
    value = str(text or "").casefold()
    return find_pincode(value) is None and not any(term in value for term in _DELIVERY_CONTEXT)


def resolve_date(day_offset: int | None, slot: str | None, today: date | None = None) -> dict[str, str] | None:
    """Return a date/slot payload in IST, moving Sunday choices to Monday."""
    if day_offset is None or day_offset < 0 or day_offset > 3:
        return None
    if slot not in {"morning", "afternoon", "evening"}:
        return None
    base = today or datetime.now(IST).date()
    picked = base + timedelta(days=day_offset)
    if picked.weekday() == 6:
        picked += timedelta(days=1)
    if picked > base + timedelta(days=3):
        return None
    return {"date": picked.isoformat(), "slot": slot}
