import asyncio
import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Writeback
from app.tms_client import TMSClient, TMSError


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    engine.dispose()


def make_client(handler, session_factory, sleeps=None, api_key="test-key"):
    async def no_sleep(seconds):
        if sleeps is not None:
            sleeps.append(seconds)

    transport = httpx.MockTransport(handler)
    return TMSClient("https://tms.test", api_key, transport=transport,
                     session_factory=session_factory, sleep=no_sleep, jitter=lambda low, high: 0)


def test_500_then_success_reuses_idempotency_key(session_factory):
    async def scenario():
        seen = []

        async def handler(request):
            seen.append(request.headers.get("Idempotency-Key"))
            if len(seen) == 1:
                return httpx.Response(500, json={"error": "temporary"})
            return httpx.Response(200, json={"updated": True})

        client = make_client(handler, session_factory)
        try:
            result = await client.set_prepaid("AWB-1")
            assert result == {"updated": True}
            assert len(seen) == 2 and seen[0] == seen[1]
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_429_waits_retry_after(session_factory):
    async def scenario():
        sleeps = []
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(429, headers={"Retry-After": "3"})
            return httpx.Response(200, json={"serviceable": True})

        client = make_client(handler, session_factory, sleeps)
        try:
            assert await client.check_pincode("600001") == {"serviceable": True}
            assert calls == 2
            assert sleeps == [3.0]
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_open_ndrs_follow_three_pages(session_factory):
    async def scenario():
        requested = []

        async def handler(request):
            page = int(request.url.params["page"])
            requested.append(page)
            next_page = page + 1 if page < 3 else None
            return httpx.Response(200, json={"items": [{"awb": f"A{page}"}], "next_page": next_page})

        client = make_client(handler, session_factory)
        try:
            events = [event async for event in client.list_open_ndrs()]
            assert requested == [1, 2, 3]
            assert [event["awb"] for event in events] == ["A1", "A2", "A3"]
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_lost_response_retry_keeps_same_key(session_factory):
    async def scenario():
        keys = []

        async def handler(request):
            keys.append(request.headers.get("Idempotency-Key"))
            if len(keys) == 1:
                # Simulate the server applying the write but the response being lost.
                raise httpx.ReadTimeout("response lost", request=request)
            return httpx.Response(200, json={"mode": "prepaid"})

        client = make_client(handler, session_factory)
        try:
            assert await client.set_prepaid("AWB-2") == {"mode": "prepaid"}
            assert len(keys) == 2 and keys[0] == keys[1]
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_completed_writeback_prevents_second_tms_call(session_factory):
    async def scenario():
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={"mode": "prepaid"})

        client = make_client(handler, session_factory)
        try:
            first = await client.set_prepaid("AWB-3")
            second = await client.set_prepaid("AWB-3")
            assert first == second == {"mode": "prepaid"}
            assert calls == 1
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_failed_retries_reconcile_write_from_shipment(session_factory):
    async def scenario():
        post_count = 0
        sleeps = []

        async def handler(request):
            nonlocal post_count
            if request.method == "POST":
                post_count += 1
                return httpx.Response(500, json={"error": "response unavailable"})
            return httpx.Response(200, json={"payment_mode": "prepaid"})

        client = make_client(handler, session_factory, sleeps)
        try:
            assert await client.set_prepaid("AWB-4") == {"reconciled": True}
            assert post_count == 5
            assert sleeps == [1, 2, 4, 8]
            with session_factory() as db:
                writeback = db.scalar(select(Writeback).where(Writeback.awb == "AWB-4"))
                assert writeback.status == "ok"
        finally:
            await client.aclose()

    asyncio.run(scenario())


def test_non_retryable_4xx_raises_status(session_factory):
    async def scenario():
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            return httpx.Response(422)

        client = make_client(handler, session_factory)
        try:
            with pytest.raises(TMSError) as error:
                await client.check_pincode("12345")
            assert getattr(error.value, "status", None) == 422
            assert calls == 1
        finally:
            await client.aclose()

    asyncio.run(scenario())
