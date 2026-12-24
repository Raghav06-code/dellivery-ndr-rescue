"""Async TMS API client with shared throttling and durable idempotent writes."""
import asyncio
import hashlib
import json
import random
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, AsyncIterator, Awaitable, Callable

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from .db import SessionLocal
from .models import Writeback


class TMSError(Exception):
    """A TMS request failed; status is None for transport or timeout failures."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class RateLimiter:
    """Async token bucket with a capacity of 25 and a one-minute refill period."""

    def __init__(self, capacity: int = 25, period: float = 60.0):
        self.capacity = capacity
        self.period = period
        self.tokens = float(capacity)
        self.updated = None
        self.lock = asyncio.Lock()

    async def acquire(self) -> None:
        loop = asyncio.get_running_loop()
        if self.updated is None:
            self.updated = loop.time()
        while True:
            async with self.lock:
                now = loop.time()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.capacity / self.period)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                wait_seconds = (1 - self.tokens) * self.period / self.capacity
            await asyncio.sleep(wait_seconds)


# One limiter per credential. Every TMSClient with the same key shares this bucket.
_rate_limiters: dict[str, RateLimiter] = {}
_rate_limiters_lock = asyncio.Lock()


def _limiter_for(api_key: str) -> RateLimiter:
    """Return the process-wide limiter assigned to this TMS API key."""
    limiter = _rate_limiters.get(api_key)
    if limiter is None:
        limiter = RateLimiter()
        _rate_limiters[api_key] = limiter
    return limiter


def _writeback_key(awb: str, action: str, payload: dict[str, Any]) -> str:
    # Stable sorting means the same logical payload always produces the same key.
    # That lets the TMS recognize every retry as the original write request.
    value = f"{awb}|{action}|{json.dumps(payload, sort_keys=True)}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _decode_body(response: httpx.Response) -> Any:
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        return response.text


def _retry_after_seconds(value: str | None) -> float:
    if not value:
        return 1.0
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 1.0


def _contains_expected(value: Any, expected: dict[str, Any]) -> bool:
    """Check if a shipment response contains all requested action fields."""
    if isinstance(value, dict):
        if all(key in value and str(value[key]) == str(item) for key, item in expected.items()):
            return True
        return any(_contains_expected(child, expected) for child in value.values())
    if isinstance(value, list):
        return any(_contains_expected(child, expected) for child in value)
    return False


def _write_visible(action: str, payload: dict[str, Any], shipment: Any) -> bool:
    """Look for write fields in a shipment after a TMS response was lost."""
    expected_fields = {
        "reattempt": {"reattempt_date": payload.get("date"), "reattempt_slot": payload.get("slot")},
        "address": {key: payload.get(key) for key in ("line1", "landmark", "city", "pincode") if key in payload},
        "payment-mode": {"payment_mode": "prepaid"},
        "rto": {"rto_reason": payload.get("reason")},
        "opt-out": {"opted_out": True},
    }
    expected = {key: value for key, value in expected_fields.get(action, {}).items() if value is not None}
    return bool(expected) and _contains_expected(shipment, expected)


class TMSClient:
    """Client for the NDR Rescue TMS endpoints.

    ``transport`` and ``session_factory`` are injectable for isolated tests.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        session_factory: sessionmaker = SessionLocal,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[float, float], float] = random.uniform,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = httpx.Timeout(10.0)
        self.limiter = _limiter_for(api_key)
        self.session_factory = session_factory
        self.sleep = sleep
        self.jitter = jitter
        self.client = httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout, transport=transport)

    async def aclose(self) -> None:
        await self.client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        on_attempt: Callable[[], None] | None = None,
    ) -> Any:
        """Send one request with the documented retry policy."""
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        backoffs = (1, 2, 4, 8)
        last_error: Exception | None = None

        for attempt in range(5):
            await self.limiter.acquire()
            if on_attempt:
                on_attempt()
            try:
                response = await self.client.request(method, path, params=params, json=payload, headers=headers)
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                last_error = exc
                if attempt == 4:
                    break
                await self.sleep(backoffs[attempt] + self.jitter(0, 0.25))
                continue

            if response.status_code == 429:
                last_error = TMSError("TMS rate limit exceeded", 429)
                if attempt == 4:
                    break
                await self.sleep(_retry_after_seconds(response.headers.get("Retry-After")))
                continue
            if 500 <= response.status_code <= 599:
                last_error = TMSError(f"TMS server error ({response.status_code})", response.status_code)
                if attempt == 4:
                    break
                await self.sleep(backoffs[attempt] + self.jitter(0, 0.25))
                continue
            if response.is_error:
                raise TMSError(f"TMS request failed ({response.status_code})", response.status_code)
            return _decode_body(response)

        if isinstance(last_error, TMSError):
            raise last_error
        raise TMSError(f"TMS request failed after retries: {last_error}") from last_error

    async def list_open_ndrs(self) -> AsyncIterator[dict[str, Any]]:
        """Yield open NDR events across every page returned by the TMS."""
        page: int | str = 1
        while page is not None:
            result = await self.request("GET", "/v1/ndr", params={"status": "open", "page": page, "per_page": 50})
            events = result.get("items", result.get("data", []))
            for event in events:
                yield event
            page = result.get("next_page")

    async def get_ndr_by_awb(self, awb: str) -> Any:
        return await self.request("GET", "/v1/ndr", params={"awb": awb})

    async def get_shipment(self, awb: str) -> Any:
        return await self.request("GET", f"/v1/shipments/{awb}")

    async def check_pincode(self, pin: str) -> Any:
        return await self.request("GET", f"/v1/pincodes/{pin}")

    async def _write(self, awb: str, action: str, payload: dict[str, Any]) -> Any:
        key = _writeback_key(awb, action, payload)
        with self.session_factory() as db:
            row = db.scalar(select(Writeback).where(Writeback.idempotency_key == key))
            if row is not None and row.status == "ok":
                # A completed key is a durable write-once marker; return the saved response.
                return json.loads(row.response_body) if row.response_body else {}
            if row is None:
                row = Writeback(awb=awb, action=action, idempotency_key=key,
                                request_payload=json.dumps(payload, sort_keys=True), status="pending")
                db.add(row)
                try:
                    db.commit()
                except IntegrityError:
                    # Another worker may have inserted the same key concurrently.
                    db.rollback()
                    row = db.scalar(select(Writeback).where(Writeback.idempotency_key == key))
                    if row is not None and row.status == "ok":
                        return json.loads(row.response_body) if row.response_body else {}
                    if row is None:
                        raise
            else:
                row.status = "pending"
                db.commit()

            def count_attempt() -> None:
                row.attempts += 1

            try:
                result = await self.request("POST", f"/v1/shipments/{awb}/{action}", payload=payload,
                                            idempotency_key=key, on_attempt=count_attempt)
            except TMSError as original_error:
                landed = False
                try:
                    shipment = await self.get_shipment(awb)
                    landed = _write_visible(action, payload, shipment)
                except TMSError:
                    pass
                if landed:
                    row.status = "ok"
                    row.response_body = json.dumps({"reconciled": True})
                    db.commit()
                    return {"reconciled": True}
                row.status = "failed"
                db.commit()
                raise original_error

            row.status = "ok"
            row.response_body = json.dumps(result, ensure_ascii=False)
            db.commit()
            return result

    async def reattempt(self, awb: str, date: str, slot: str, note: str) -> Any:
        return await self._write(awb, "reattempt", {"date": date, "slot": slot, "note": note})

    async def update_address(self, awb: str, line1: str, landmark: str, city: str, pincode: str) -> Any:
        return await self._write(awb, "address", {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode})

    async def set_prepaid(self, awb: str) -> Any:
        return await self._write(awb, "payment-mode", {"mode": "prepaid"})

    async def mark_rto(self, awb: str, reason: str) -> Any:
        return await self._write(awb, "rto", {"reason": reason})

    async def opt_out(self, awb: str) -> Any:
        return await self._write(awb, "opt-out", {})
