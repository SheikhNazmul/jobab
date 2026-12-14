"""Messenger/IG contact name+picture fetch and backfill (mocked Graph)."""
import uuid
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest

from app.core.http import set_transport
from app.core.utils import utcnow
from app.modules.channels import ingest
from app.modules.channels.adapters import meta
from app.modules.channels.models import ChannelType


@pytest.fixture(autouse=True)
def _schema():
    yield
    set_transport(None)


def graph(handler):
    set_transport(httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_messenger_profile_fields_and_name():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={
            "first_name": "Sajal", "last_name": "Akand",
            "profile_pic": "https://cdn.example/p.jpg", "id": "123"})

    graph(handler)
    out = await meta.fetch_profile("tok", "123", ChannelType.MESSENGER)
    assert out == {"name": "Sajal Akand",
                   "profile_pic": "https://cdn.example/p.jpg"}
    assert "fields=first_name%2Clast_name%2Cprofile_pic" in seen["url"]
    assert "tok" not in seen["url"]  # token in header only
    assert seen["auth"] == "Bearer tok"


@pytest.mark.asyncio
async def test_instagram_username_fallback():
    def handler(request):
        assert "username" in str(request.url)
        return httpx.Response(200, json={
            "username": "sajal.shop", "profile_pic": "https://cdn.example/i.jpg"})

    graph(handler)
    out = await meta.fetch_profile("tok", "9", ChannelType.INSTAGRAM)
    assert out["name"] == "@sajal.shop"
    assert out["profile_pic"].endswith("i.jpg")


@pytest.mark.asyncio
async def test_permission_error_is_graceful():
    graph(lambda r: httpx.Response(403, json={"error": {"code": 10}}))
    out = await meta.fetch_profile("tok", "123", ChannelType.MESSENGER)
    assert out == {"name": "", "profile_pic": ""}


class FakeSession:
    async def flush(self):
        pass


def contact(**kw):
    base = dict(name="", profile_pic="", profile_fetched_at=None,
                external_id="123")
    return SimpleNamespace(**{**base, **kw})


def channel(type_=ChannelType.MESSENGER):
    return SimpleNamespace(id=uuid.uuid4(), type=type_)


@pytest.mark.asyncio
async def test_backfill_unnamed_contact_on_message(monkeypatch):
    async def fake_fetch(token, user_id, type_):
        return {"name": "Real Name", "profile_pic": "https://cdn.example/p.jpg"}

    monkeypatch.setattr(ingest.meta, "fetch_profile", fake_fetch)
    monkeypatch.setattr(ingest.channels, "channel_token", lambda ch: "tok")
    c = contact()  # existing unnamed contact
    await ingest.enrich_contact_profile(FakeSession(), channel(), c)
    assert c.name == "Real Name"
    assert c.profile_pic.endswith("p.jpg")
    assert c.profile_fetched_at is not None


@pytest.mark.asyncio
async def test_cached_profile_not_refetched(monkeypatch):
    calls = []

    async def fake_fetch(*a):
        calls.append(a)
        return {"name": "X", "profile_pic": "y"}

    monkeypatch.setattr(ingest.meta, "fetch_profile", fake_fetch)
    monkeypatch.setattr(ingest.channels, "channel_token", lambda ch: "tok")
    c = contact(name="Real Name", profile_pic="https://cdn.example/p.jpg")
    await ingest.enrich_contact_profile(FakeSession(), channel(), c)
    assert calls == []


@pytest.mark.asyncio
async def test_recent_failure_throttled_then_retried(monkeypatch):
    calls = []

    async def fake_fetch(*a):
        calls.append(a)
        return {"name": "", "profile_pic": ""}

    monkeypatch.setattr(ingest.meta, "fetch_profile", fake_fetch)
    monkeypatch.setattr(ingest.channels, "channel_token", lambda ch: "tok")
    c = contact(profile_fetched_at=utcnow() - timedelta(hours=1))
    await ingest.enrich_contact_profile(FakeSession(), channel(), c)
    assert calls == []  # within 24h retry window
    c.profile_fetched_at = utcnow() - timedelta(hours=25)
    await ingest.enrich_contact_profile(FakeSession(), channel(), c)
    assert len(calls) == 1
    assert c.name == ""  # fallback stays, no crash


@pytest.mark.asyncio
async def test_webchat_and_no_token_skipped(monkeypatch):
    calls = []

    async def fake_fetch(*a):
        calls.append(a)
        return {"name": "X", "profile_pic": "y"}

    monkeypatch.setattr(ingest.meta, "fetch_profile", fake_fetch)
    monkeypatch.setattr(ingest.channels, "channel_token", lambda ch: "")
    await ingest.enrich_contact_profile(
        FakeSession(), channel(ChannelType.WEBCHAT), contact())
    await ingest.enrich_contact_profile(FakeSession(), channel(), contact())
    assert calls == []
