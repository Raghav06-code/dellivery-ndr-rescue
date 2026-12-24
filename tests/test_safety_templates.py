import pytest

from app.agent.templates import (
    LANGUAGES,
    _OPENINGS,
    abuse_close,
    ask_address_parts,
    ask_slot,
    bad_pincode,
    confirm_address,
    confirm_prepaid,
    confirm_reattempt,
    confirm_rto,
    done_address,
    done_prepaid,
    done_reattempt,
    done_rto,
    no_promise_reply,
    off_topic_redirect,
    optout_confirm,
    pincode_not_serviceable,
    reminder,
)
from app.safety import mask_pii, no_promise_guard


def test_pii_masking_covers_phone_email_and_labeled_customer_fields():
    text = "Name: Priya Sharma; Address: 12 MG Road; phone +91 98765 43210; email priya@example.com"
    masked = mask_pii(text)
    assert "Priya Sharma" not in masked
    assert "12 MG Road" not in masked
    assert "+91 98765 43210" not in masked
    assert "priya@example.com" not in masked
    assert all(token in masked for token in ("[NAME]", "[ADDRESS]", "[PHONE]", "[EMAIL]"))


def test_pii_masking_accepts_known_customer_name_and_address_values():
    text = "Call Rohan Mehta at 9876543210 about 4 Lake View Road."
    masked = mask_pii(text, name="Rohan Mehta", address="4 Lake View Road")
    assert "Rohan Mehta" not in masked and "Lake View Road" not in masked
    assert "[NAME]" in masked and "[ADDRESS]" in masked and "[PHONE]" in masked


def test_pii_masking_handles_spoken_name_and_address_labels():
    masked = mask_pii("My name is Nisha and my address is 22 Park Street.")
    assert "Nisha" not in masked and "22 Park Street" not in masked
    assert "[NAME]" in masked and "[ADDRESS]" in masked
    assert "12 MG Road" not in mask_pii("Please deliver to 12 MG Road, Pune.")


@pytest.mark.parametrize("phrase", [
    "We can give a discount.", "Refund has been issued.", "Ask for cashback.",
    "Enjoy free delivery.", "आपको छूट मिलेगी।", "रिफंड मिल जाएगा।", "தள்ளுபடி வழங்கப்படும்.",
])
def test_no_promise_guard_rejects_prohibited_promises(phrase):
    with pytest.raises(ValueError):
        no_promise_guard(phrase)


def test_no_promise_reply_is_the_only_template_exception():
    expected = {
        "en": "I cannot offer discounts or refunds; I can reschedule delivery or arrange return.",
        "hinglish": "Main discount ya refund offer nahi kar sakta; delivery reschedule ya return arrange kar sakta hoon.",
        "hi": "मैं छूट या रिफंड नहीं दे सकता; डिलीवरी का समय बदल सकता हूँ या वापसी करा सकता हूँ।",
        "ta": "தள்ளுபடி அல்லது பணத்திருப்பம் வழங்க முடியாது; விநியோகத்தை மாற்றலாம் அல்லது திருப்பி அனுப்பலாம்.",
    }
    for language in LANGUAGES:
        assert no_promise_reply(language) == expected[language]
    with pytest.raises(ValueError):
        no_promise_guard(expected["en"])


def test_opening_templates_cover_each_reason_and_hide_contact_details():
    for reason, translations in _OPENINGS.items():
        assert set(translations) == set(LANGUAGES)
        for language, template in translations.items():
            text = template.format(brand="Acme", item_name="shirt")
            assert "Acme" in text and "shirt" in text
            assert "address" not in text.casefold() and "9876543210" not in text
    assert set(_OPENINGS) == {
        "CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED",
        "CUSTOMER_REFUSED", "COD_NOT_READY",
    }


def test_all_situation_templates_render_in_all_four_languages():
    helpers = [ask_slot, ask_address_parts, bad_pincode, pincode_not_serviceable,
               confirm_address, confirm_prepaid, confirm_rto, done_address, done_prepaid,
               done_rto, reminder, optout_confirm, abuse_close, off_topic_redirect]
    for language in LANGUAGES:
        assert all(helper(language) for helper in helpers)
        assert "6" in bad_pincode(language) or language != "en"
        assert confirm_reattempt(language, "2026-12-24", "morning")
        assert done_reattempt(language, "2026-12-24", "morning")
    assert "6-digit pincode" in bad_pincode("en")
