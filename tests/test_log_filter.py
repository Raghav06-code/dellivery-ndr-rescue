import logging

from app.main import MaskPIILogFilter


def test_uvicorn_access_log_keeps_formatter_args_unchanged():
    message = '%s - "%s %s HTTP/%s" %s'
    args = ("127.0.0.1:8000", "GET", "/healthz", "1.1", 200)
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, message, args, None)

    assert MaskPIILogFilter().filter(record) is True
    assert record.msg == message
    assert record.args == args


def test_regular_app_log_masks_phone_number():
    record = logging.LogRecord("app.main", logging.INFO, "", 0,
                               "customer phone: %s", ("+91 9876543212",), None)

    assert MaskPIILogFilter().filter(record) is True
    assert "[PHONE]" in record.msg
    assert "9876543212" not in record.msg
    assert "9876543212" not in str(record.args)
