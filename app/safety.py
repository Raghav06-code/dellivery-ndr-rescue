"""PII masking and guardrails for messages sent to customers."""
import re

_PHONE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9](?:[\s-]?\d){9}(?!\d)")
_EMAIL = re.compile(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b")
_LABELED_NAME = re.compile(r"(?i)\b(?:customer\s+)?name\s*[:=]\s*[^\n,;]+")
_LABELED_ADDRESS = re.compile(r"(?i)\b(?:customer\s+)?address\s*[:=]\s*[^\n;]+")
_SPOKEN_NAME = re.compile(
    r"(?i)\b(?:my name is|this is|i am|i'm)\s+[^\n,;.!?]+?"
    r"(?=\s+(?:and\b|my address\b|address\b|phone\b|email\b)|[,;.!?]|$)"
)
_SPOKEN_ADDRESS = re.compile(r"(?i)\b(?:my address is|i live at)\s+[^\n.!?;]+")
_INDIAN_ADDRESS = re.compile(
    r"(?i)\b(?:flat|house|plot|door|apartment|building|bungalow|shop|unit)\s*"
    r"[\w#/-]+(?:\s+[^,;\n]+){0,5}"
)
_PIN = re.compile(r"(?i)\b(?:pincode|pin)\s*[:#-]?\s*\d{5,6}\b")
_STREET_ADDRESS = re.compile(
    r"(?i)\b\d{1,4}\s+[\w .'-]{1,60}?\b(?:road|rd|street|st|nagar|colony|apartments?|sector|lane|cross|layout|society|marg)\b"
    r"(?:[, #\w/-]*)"
)
_PROMISE = re.compile(
    r"(?i)(?<!\w)(?:refunds?|discounts?|cashback|free\s+delivery|छूट|रिफंड|தள்ளுபடி)(?!\w)"
)


def mask_pii(text: str, *, name: str | None = None, address: str | None = None) -> str:
    """Mask emails, Indian phone numbers, labeled fields, and supplied customer values.

    Pass known customer name/address values when available. Labeled forms such as
    ``Name: Priya`` and ``Address: ...`` are also detected without those arguments.
    """
    masked = str(text or "")
    if name:
        masked = re.sub(re.escape(name), "[NAME]", masked, flags=re.IGNORECASE)
    if address:
        masked = re.sub(re.escape(address), "[ADDRESS]", masked, flags=re.IGNORECASE)
    masked = _EMAIL.sub("[EMAIL]", masked)
    masked = _PHONE.sub("[PHONE]", masked)
    masked = _LABELED_NAME.sub("name: [NAME]", masked)
    masked = _SPOKEN_NAME.sub("[NAME]", masked)
    masked = _LABELED_ADDRESS.sub("address: [ADDRESS]", masked)
    masked = _SPOKEN_ADDRESS.sub("[ADDRESS]", masked)
    masked = _INDIAN_ADDRESS.sub("[ADDRESS]", masked)
    masked = _STREET_ADDRESS.sub("[ADDRESS]", masked)
    return _PIN.sub("[ADDRESS]", masked)


def no_promise_guard(text: str, *, allow_refusal_template: bool = False) -> str:
    """Reject commercial promises; the explicit refusal template is the sole exception."""
    value = str(text)
    if not allow_refusal_template and _PROMISE.search(value):
        raise ValueError("Outgoing message contains a prohibited promise")
    return value
