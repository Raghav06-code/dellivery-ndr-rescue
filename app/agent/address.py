"""Rules-first extraction of address line, landmark, and pincode."""
import re
from .parser import find_pincode

_FILLERS = (
    re.compile(r"(?i)^\s*the address is wrong\s*\.\s*it is\s*"),
    re.compile(r"(?i)^\s*address galat hai\s*\.\s*"),
    re.compile(r"(?i)^\s*ghar ka number missing tha\s*\.\s*"),
    re.compile(r"(?i)^\s*house no is missing\s*\.\s*full address\s*:\s*"),
    re.compile(r"^\s*पता गलत है\s*[।.]\s*"),
    re.compile(r"^\s*முகவரி தவறு\s*[।.]\s*"),
)

_BEFORE_MARKER = re.compile(r"(?i)\b(?:near|next to|landmark)\b|के पास|அருகில்")
_AFTER_MARKER = re.compile(r"(?i)\b(?:ke paas)\b|के पास|அருகில்")
_PIN_WORD = re.compile(r"(?i)\b(?:pincode|pin)\s*[:#-]?\s*")
_PIN_NUMBER = re.compile(r"(?<!\d)(\d{5,6})(?!\d)")


def _strip_filler(text: str) -> str:
    result = text.strip()
    for pattern in _FILLERS:
        result = pattern.sub("", result, count=1)
    return result.strip()


def _trim_landmark(value: str) -> str:
    value = value.strip(" ,.;:।")
    # A trailing pincode label and any later text are not part of the landmark.
    pin_word = _PIN_WORD.search(value)
    if pin_word:
        value = value[:pin_word.start()]
    pin_number = _PIN_NUMBER.search(value)
    if pin_number:
        value = value[:pin_number.start()]
    return value.strip(" ,.;:।")


def parse_address(text: str) -> dict[str, str | bool | None]:
    """Parse address parts from a full address or a pincode-only correction.

    A pincode is format-valid only when it has six digits. Serviceability is
    checked separately by the TMS client.
    """
    value = _strip_filler(str(text or ""))
    pin_match = _PIN_NUMBER.search(value)
    pincode = pin_match.group(1) if pin_match else None
    pincode_valid = bool(pincode and len(pincode) == 6)

    line1 = None
    landmark = None
    marker = _BEFORE_MARKER.search(value)
    if marker:
        # For "near X", "landmark X", or Tamil/Hindi suffix markers,
        # the address before the comma nearest the marker is the landmark.
        marker_text = marker.group(0)
        prefix = value[:marker.start()].rstrip(" ,.;:।")
        suffix = value[marker.end():]
        if marker_text.casefold() in {"near", "next to", "landmark"}:
            landmark = _trim_landmark(suffix)
            line1 = prefix or None
        else:
            comma = max(prefix.rfind(","), prefix.rfind(";"))
            landmark = _trim_landmark(prefix[comma + 1:])
            line1 = prefix[:comma].strip(" ,.;:।") or None
    else:
        marker = _AFTER_MARKER.search(value)
        if marker:
            prefix = value[:marker.start()].rstrip(" ,.;:।")
            comma = max(prefix.rfind(","), prefix.rfind(";"))
            landmark = _trim_landmark(prefix[comma + 1:])
            line1 = prefix[:comma].strip(" ,.;:।") or None

    # Remove any trailing pincode from a line when no explicit marker preceded it.
    if line1:
        line1 = _PIN_WORD.sub("", line1).strip(" ,.;:।")
    return {
        "line1": line1,
        "landmark": landmark or None,
        "pincode": pincode,
        "pincode_valid_format": pincode_valid,
    }


def extract_address_parts(text: str) -> dict[str, str | None]:
    """Compatibility wrapper for callers that only need the three address values."""
    parsed = parse_address(text)
    return {key: parsed[key] for key in ("line1", "landmark", "pincode")}
