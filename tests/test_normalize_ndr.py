from app.main import _normalize_ndr


def test_normalize_ndr_keeps_order_items_inside_live_tms_event():
    response = {
        "data": [
            {
                "ndr_id": "NDR967700014",
                "awb": "DLV9677100013",
                "brand": "Sugar Cosmetics",
                "reason_code": "ADDRESS_ISSUE",
                "attempt_no": 1,
                "attempted_at": "2026-12-22T01:31:53.841Z",
                "payment_mode": "COD",
                "cod_amount": 349,
                "customer": {"name": "Customer", "phone": "+91 9876543212",
                             "preferred_language": "en"},
                "address": {"line1": "Flat 302", "city": "Pune", "pincode": "411021"},
                "items": [{"sku": "SKU8984", "name": "Pillow", "qty": 1}],
                "status": "open",
            }
        ],
        "page": 1,
        "per_page": 1,
        "total": 1,
        "next_page": None,
    }

    event = _normalize_ndr(response, "DLV9677100013")

    assert event["reason_code"] == "ADDRESS_ISSUE"
    assert event["awb"] == "DLV9677100013"
    assert "sku" not in event
    assert event["items"][0]["sku"] == "SKU8984"


def test_normalize_ndr_leaves_flat_event_and_sets_only_missing_defaults():
    event = {"awb": "DLV-1", "reason_code": "ADDRESS_ISSUE", "brand": "Acme"}

    assert _normalize_ndr(event, "fallback-awb") == {
        "awb": "DLV-1",
        "reason_code": "ADDRESS_ISSUE",
        "brand": "Acme",
        "ndr_id": "eval-fallback-awb",
    }


def test_normalize_ndr_unwraps_a_list_to_its_first_event():
    inner = {"ndr_id": "NDR-1", "reason_code": "CUSTOMER_REFUSED"}

    event = _normalize_ndr([inner], "DLV-1")

    assert event == {"ndr_id": "NDR-1", "reason_code": "CUSTOMER_REFUSED", "awb": "DLV-1"}
