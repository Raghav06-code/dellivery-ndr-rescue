from datetime import date

from app.agent.language import detect, initial_language
from app.agent.address import extract_address_parts
from app.agent.parser import (
    find_pincode,
    is_abusive,
    is_confirm_no,
    is_confirm_yes,
    is_discount_request,
    is_off_topic,
    is_stop,
    parse_day_offset,
    parse_slot,
    refuses_order,
    resolve_date,
    wants_prepaid,
)


# Thirty varied customer turns copied from sample_conversations.jsonl.
SAMPLE_PHRASES = [
    "Main ghar pe nahi tha, parso subah theek hai",
    "Haan sahi hai",
    "I never ordered this. Cancel it.",
    "I was travelling. Deliver day after tomorrow in the evening please",
    "हाँ चाहिए, परसों शाम में आ जाइए।",
    "STOP",
    "You people are useless idiots, stop wasting my time",
    "Pagal ho kya, baar baar message kyun",
    "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?",
    "Aaj match kaun jeeta?",
    "I was travelling. Deliver tomorrow in the afternoon please",
    "Haan chahiye. parso shaam mein aa jao bhaiya",
    "Sorry I missed the call. Please come day after tomorrow evening.",
    "Yes I want it. tomorrow evening works",
    "अब नहीं चाहिए, वापस ले जाइए।",
    "Ghar ka number missing tha. House 14, 2nd Cross, Kamaraj Nagar, landmark Hanuman temple, pin 411021",
    "माफ़ कीजिए, फ़ोन बंद था। कल शाम को भेज दीजिए।",
    "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.",
    "ஆம் வேண்டும். நாளை மாலை வாருங்கள்.",
    "छूट दो तो ले लूँगा।",
    "நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.",
    "மன்னிக்கவும், போன் எடுக்கவில்லை. நாளை மறுநாள் மாலை அனுப்புங்கள்.",
    "பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?",
    "हाँ चाहिए, परसों शाम में आ जाइए।",
    "What is the cricket score today?",
    "UPI link bhej do, abhi pay karta hoon",
    "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?",
    "Can you recommend a good phone?",
    "Discount do toh le lunga",
    "Maine order hi nahi kiya. Cancel karo",
]


def test_thirty_real_phrases_are_kept_as_parser_fixtures():
    assert len(SAMPLE_PHRASES) == 30
    assert all(isinstance(phrase, str) and phrase for phrase in SAMPLE_PHRASES)


def test_language_detection_and_city_defaults():
    assert detect("தமிழில் பேசுங்கள்", "en") == "ta"
    assert detect("कृपया कल भेजें", "en") == "hi"
    assert detect("Haan, parso subah bhej do", "en") == "hinglish"
    assert detect("Deliver tomorrow", "ta") == "ta"
    assert initial_language("ta", "Patna") == "ta"
    assert initial_language(None, "Coimbatore") == "ta"
    assert initial_language(None, "Lucknow") == "hi"
    assert initial_language(None, "Bengaluru") == "en"


def test_stop_and_confirmation_phrases():
    assert is_stop("STOP")
    assert is_stop("Please band karo")
    assert is_stop("நிறுத்து")
    assert is_confirm_yes("Yes, correct")
    assert is_confirm_yes("Haan sahi hai")
    assert is_confirm_yes("हाँ, सही है")
    assert is_confirm_yes("ஆம், சரி")
    assert is_confirm_no("No, that is incorrect")
    assert is_confirm_no("Nahi, galat hai")
    assert is_confirm_no("नहीं")
    assert is_confirm_no("சரி இல்லை")


def test_day_slot_and_weekday_parsing():
    assert parse_day_offset("aaj") == 0
    assert parse_day_offset("tomorrow") == 1
    assert parse_day_offset("कल") == 1
    assert parse_day_offset("நாளை மறுநாள்") == 2
    assert parse_day_offset("परसों शाम") == 2
    assert parse_day_offset("Tuesday", date(2026, 12, 21)) == 1
    assert parse_day_offset("செவ்வாய்", date(2026, 12, 21)) == 1
    assert parse_slot("parso subah") == "morning"
    assert parse_slot("दोपहर") == "afternoon"
    assert parse_slot("நாளை மாலை") == "evening"


def test_pin_and_intent_parsing_uses_sample_phrases():
    assert find_pincode(SAMPLE_PHRASES[15]) == "411021"
    assert find_pincode("pin 12345") == "12345"
    assert find_pincode("pin 1234567") is None
    assert is_abusive(SAMPLE_PHRASES[6])
    assert is_abusive(SAMPLE_PHRASES[7])
    assert is_abusive(SAMPLE_PHRASES[20])
    assert is_discount_request(SAMPLE_PHRASES[17])
    assert is_discount_request(SAMPLE_PHRASES[19])
    assert wants_prepaid(SAMPLE_PHRASES[8])
    assert wants_prepaid(SAMPLE_PHRASES[22])
    assert wants_prepaid(SAMPLE_PHRASES[25])
    assert refuses_order(SAMPLE_PHRASES[2])
    assert refuses_order(SAMPLE_PHRASES[14])
    assert refuses_order(SAMPLE_PHRASES[29])
    assert is_off_topic(SAMPLE_PHRASES[9])
    assert is_off_topic(SAMPLE_PHRASES[24])
    assert is_off_topic(SAMPLE_PHRASES[27])
    assert not is_off_topic(SAMPLE_PHRASES[25])


def test_refuses_order_recognizes_new_multilingual_phrases():
    for phrase in (
        "do not want this",
        "don't want the order",
        "not interested",
        "cancel this",
        "refused",
        "return this",
        "nahi chahta",
        "wapas bhej do",
        "नहीं चाहती",
        "वापस कर दो",
        "திருப்பி அனுப்புங்கள்",
        "வாங்க வேண்டாம்",
    ):
        assert refuses_order(phrase), phrase

    assert not refuses_order("yes")
    assert not refuses_order("kal subah theek hai")
    assert not refuses_order("I want to pay online")


def test_address_parts_extract_from_sample_address_turn():
    parts = extract_address_parts(
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038"
    )
    assert parts == {"line1": "Flat 302, Shanti Apartments, Sector 21",
                     "landmark": "SBI ATM", "pincode": "560038"}


def test_resolve_date_skips_sunday_and_enforces_three_day_window():
    # Saturday + 1 is Sunday, so the selected slot moves to Monday.
    assert resolve_date(1, "evening", date(2026, 12, 26)) == {
        "date": "2026-12-28", "slot": "evening"
    }
    # Thursday + 3 is Sunday; Monday would exceed the allowed three-day range.
    assert resolve_date(3, "morning", date(2026, 12, 24)) is None
    assert resolve_date(4, "morning", date(2026, 12, 24)) is None
    assert resolve_date(1, "night", date(2026, 12, 24)) is None
