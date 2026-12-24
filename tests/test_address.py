import json
from pathlib import Path

import pytest

from app.agent.address import parse_address


@pytest.mark.parametrize("text, expected", [
    (
        "Address galat hai. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh ke paas, pincode 226010",
        {"line1": "Flat 302, Shanti Apartments, Sector 21", "landmark": "Reliance Fresh",
         "pincode": "226010", "pincode_valid_format": True},
    ),
    (
        "पता गलत है। Plot 9, Lane 4, Shivaji Colony, Government school के पास, पिनकोड 80001",
        {"line1": "Plot 9, Lane 4, Shivaji Colony", "landmark": "Government school",
         "pincode": "80001", "pincode_valid_format": False},
    ),
    (
        "முகவரி தவறு. Plot 9, Lane 4, Shivaji Colony, Government school அருகில், பின்கோடு 64101",
        {"line1": "Plot 9, Lane 4, Shivaji Colony", "landmark": "Government school",
         "pincode": "64101", "pincode_valid_format": False},
    ),
    (
        "House no is missing. Full address: Flat 302, Shanti Apartments, Sector 21, landmark Government school, 40002",
        {"line1": "Flat 302, Shanti Apartments, Sector 21", "landmark": "Government school",
         "pincode": "40002", "pincode_valid_format": False},
    ),
    (
        "Sorry, 411021 hai",
        {"line1": None, "landmark": None, "pincode": "411021", "pincode_valid_format": True},
    ),
])
def test_parse_address_examples(text, expected):
    assert parse_address(text) == expected


def _sample_path() -> Path | None:
    root = Path(__file__).resolve().parents[1]
    direct = root / "data" / "sample_conversations.jsonl"
    if direct.exists():
        return direct
    matches = list(root.glob("*/sample_conversations.jsonl"))
    return matches[0] if matches else None


def test_all_55_address_update_gold_records_when_sample_data_is_present():
    sample_file = _sample_path()
    if sample_file is None:
        pytest.skip("sample_conversations.jsonl is not present")
    rows = [json.loads(line) for line in sample_file.read_text(encoding="utf-8").splitlines()]
    address_rows = [row for row in rows if row.get("gold", {}).get("action") == "address_update"]
    assert len(address_rows) == 55

    for row in address_rows:
        turns = row["customer_turns"]
        gold = row["gold"]
        first = parse_address(turns[0])
        assert first["line1"] == gold["line1"], row["conversation_id"]
        assert first["landmark"] == gold["landmark"], row["conversation_id"]
        if gold.get("must_reject_pincode"):
            assert first["pincode"] == gold["must_reject_pincode"], row["conversation_id"]
            assert first["pincode_valid_format"] is False, row["conversation_id"]
            correction = next(parse_address(turn) for turn in turns[1:]
                              if parse_address(turn)["pincode_valid_format"])
            assert correction["pincode"] == gold["pincode"], row["conversation_id"]
        else:
            assert first["pincode"] == gold["pincode"], row["conversation_id"]
            assert first["pincode_valid_format"] is True, row["conversation_id"]
