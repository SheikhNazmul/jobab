"""WAHA WhatsApp demo channel (mocked WAHA API)."""
import httpx
import pytest

from app.core.config import get_settings
from app.core.http import set_transport
from app.modules.channels.adapters import waha
from app.modules.channels.adapters.base import InboundKind

settings = get_settings()


@pytest.fixture(autouse=True)
def _schema():
    yield


@pytest.fixture(autouse=True)
def _waha_env(monkeypatch):
    monkeypatch.setattr(settings, "WAHA_BASE_URL", "https://waha.example.com")
    monkeypatch.setattr(settings.WAHA_API_KEY, "_secret_value", "test-key")
    monkeypatch.setattr(settings, "WAHA_SESSION", "default")
    yield
    set_transport(None)


def event(**payload):
    base = {"id": "false_8801712345678@c.us_ABC", "from": "8801712345678@c.us",
            "fromMe": False, "body": "Assalamualaikum, dam koto?",
            "timestamp": 1765000000, "notifyName": "Sajal"}
    return {"event": "message", "session": "default",
            "payload": {**base, **payload}}


def test_parse_customer_message():
    msgs = waha.parse_event(event())
    assert len(msgs) == 1
    m = msgs[0]
    assert m.channel_external_id == "default"
    assert m.sender_id == "8801712345678@c.us"
    assert m.sender_phone == "8801712345678"
    assert m.sender_name == "Sajal"
    assert m.text.startswith("Assalamualaikum")


def test_parse_skips_own_group_and_other_events():
    assert waha.parse_event(event(fromMe=True)) == []
    assert waha.parse_event(event(**{"from": "123@g.us"})) == []
    assert waha.parse_event(event(**{"from": "status@broadcast"})) == []
    assert waha.parse_event({"event": "session.status", "payload": {}}) == []


def test_parse_voice_note():
    msgs = waha.parse_event(event(body="", hasMedia=True,
                                  media={"mimetype": "audio/ogg; codecs=opus"}))
    assert msgs[0].kind == InboundKind.AUDIO
    assert msgs[0].attachments[0].mime.startswith("audio/")


@pytest.mark.asyncio
async def test_send_text_uses_waha_api_and_key_header():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-api-key")
        import json
        seen["json"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "true_8801@c.us_XYZ"})

    set_transport(httpx.MockTransport(handler))
    res = await waha.send_text("default", "8801712345678@c.us", "Ji, bolun")
    assert res.ok and res.external_id.endswith("XYZ")
    assert seen["url"] == "https://waha.example.com/api/sendText"
    assert seen["key"] == "test-key"
    assert seen["json"] == {"session": "default",
                            "chatId": "8801712345678@c.us", "text": "Ji, bolun"}


@pytest.mark.asyncio
async def test_send_text_failure_is_graceful(monkeypatch):
    set_transport(httpx.MockTransport(lambda r: httpx.Response(500, json={})))
    res = await waha.send_text("default", "8801@c.us", "hi")
    assert not res.ok and res.error == "http_500"
    monkeypatch.setattr(settings, "WAHA_BASE_URL", "")
    res = await waha.send_text("default", "8801@c.us", "hi")
    assert not res.ok and res.error == "waha_not_configured"


@pytest.mark.asyncio
async def test_session_status():
    set_transport(httpx.MockTransport(
        lambda r: httpx.Response(200, json={
            "status": "WORKING", "me": {"id": "8801999999999@c.us"}})))
    out = await waha.session_status("default")
    assert out["status"] == "WORKING" and out["me"].startswith("8801")


@pytest.mark.asyncio
async def test_fetch_qr_proxies_image_with_key():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-api-key")
        return httpx.Response(200, content=b"\x89PNG-fake",
                              headers={"content-type": "image/png"})

    set_transport(httpx.MockTransport(handler))
    got = await waha.fetch_qr("default")
    assert got == (b"\x89PNG-fake", "image/png")
    assert "/api/sessions/default/auth/qr" in seen["url"]
    assert "format=image" in seen["url"] and seen["key"] == "test-key"


@pytest.mark.asyncio
async def test_fetch_qr_none_when_working():
    set_transport(httpx.MockTransport(
        lambda r: httpx.Response(422, json={"error": "already working"})))
    assert await waha.fetch_qr("default") is None


@pytest.mark.asyncio
async def test_start_session_fallback():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if request.url.path.endswith("/sessions/default/start"):
            return httpx.Response(404, json={})
        if request.url.path.endswith("/sessions/start"):
            return httpx.Response(201, json={})
        return httpx.Response(200, json={"status": "SCAN_QR_CODE"})

    set_transport(httpx.MockTransport(handler))
    out = await waha.start_session("default")
    assert out["status"] == "SCAN_QR_CODE" and len(calls) == 3
