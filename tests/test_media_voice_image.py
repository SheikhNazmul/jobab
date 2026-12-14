"""Voice-note + image understanding: download limits, multimodal parts,
history wiring. All mocked — no network, no API keys, no DB."""

import base64

import httpx
import pytest

from app.core.errors import AppError
from app.core.http import set_transport
from app.modules.agent import media
from app.modules.agent.runtime import _history
from app.modules.inbox.models import Conversation, Direction, Message, Sender


@pytest.fixture(autouse=True)
def _schema():
    yield


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch):
    async def fake_assert(url, *, host_suffixes=None):
        if "evil.example" in url or not url.startswith("https://"):
            raise AppError("bad", code="bad_url")
        return url

    monkeypatch.setattr(media, "assert_public_url", fake_assert)
    yield
    set_transport(None)


def _serve(handler):
    set_transport(httpx.MockTransport(handler))


def test_content_part_shapes():
    img = media.content_part("image", b"\xff\xd8jpeg", "image/jpeg")
    assert img["type"] == "image_url"
    assert img["image_url"]["url"] == (
        "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8jpeg").decode()
    )
    aud = media.content_part("audio", b"voice", "audio/mp4")
    assert aud == {"type": "input_audio",
                   "input_audio": {"data": base64.b64encode(b"voice").decode(),
                                   "format": "mp4"}}
    assert media.content_part("audio", b"v", "audio/mpeg")["input_audio"]["format"] == "mp3"
    assert media.content_part("audio", b"v", "audio/x-m4a")["input_audio"]["format"] == "mp4"


async def test_prepare_voice_and_image():
    def handler(request):
        if "voice" in str(request.url):
            return httpx.Response(200, content=b"fake-m4a",
                                  headers={"content-type": "audio/mp4"})
        return httpx.Response(200, content=b"fake-jpeg",
                              headers={"content-type": "image/jpeg"})

    _serve(handler)
    prepared = await media.prepare([
        {"kind": "audio", "url": "https://cdn.fbsbx.com/voice.m4a", "mime": ""},
        {"kind": "image", "url": "https://scontent.fbcdn.net/p.jpg", "mime": ""},
        {"kind": "file", "url": "https://scontent.fbcdn.net/x.pdf", "mime": ""},
    ])
    assert prepared.kinds == ["audio", "image"]
    assert [p["type"] for p in prepared.parts] == ["input_audio", "image_url"]
    assert prepared.attachments[0]["status"] == "downloaded"
    assert prepared.attachments[0]["mime"] == "audio/mp4"
    assert prepared.attachments[0]["size_bytes"] == len(b"fake-m4a")
    assert "status" not in prepared.attachments[2]  # files untouched


async def test_prepare_rejects_bad_host_type_and_size(monkeypatch):
    _serve(lambda r: httpx.Response(
        200, content=b"x" * 64, headers={"content-type": "text/html"}))
    prepared = await media.prepare([
        {"kind": "image", "url": "https://evil.example/p.jpg", "mime": ""},
        {"kind": "image", "url": "https://scontent.fbcdn.net/p.jpg", "mime": ""},
    ])
    assert prepared.parts == []
    assert prepared.failed_kinds == ["image", "image"]
    assert prepared.attachments[0]["status"] == "bad_url"
    assert prepared.attachments[1]["status"] == "unsupported_type"

    monkeypatch.setattr(media.settings, "MEDIA_MAX_IMAGE_BYTES", 10)
    _serve(lambda r: httpx.Response(
        200, content=b"x" * 64, headers={"content-type": "image/png"}))
    prepared = await media.prepare(
        [{"kind": "image", "url": "https://scontent.fbcdn.net/p.png", "mime": ""}])
    assert prepared.attachments[0]["status"] == "too_large"
    assert prepared.parts == []


async def test_prepare_caps_attachment_count():
    _serve(lambda r: httpx.Response(
        200, content=b"img", headers={"content-type": "image/jpeg"}))
    prepared = await media.prepare([
        {"kind": "image", "url": f"https://scontent.fbcdn.net/{i}.jpg", "mime": ""}
        for i in range(5)
    ])
    assert len(prepared.parts) == media.settings.MEDIA_MAX_ATTACHMENTS


async def test_download_follows_meta_redirect_only():
    def handler(request):
        if "redir" in str(request.url):
            return httpx.Response(
                302, headers={"location": "https://evil.example/steal.jpg"})
        return httpx.Response(200, content=b"img",
                              headers={"content-type": "image/jpeg"})

    _serve(handler)
    _data, _mime, error = await media.download(
        "https://scontent.fbcdn.net/redir.jpg", "image")
    assert error == "bad_url"


def test_media_instruction_and_resend():
    note = media.media_instruction(["audio", "image"])
    assert "Bangla voice gets a Bangla text reply" in note
    assert "blurry" in note and "search_products" in note
    assert "ভয়েস" in media.RESEND_TEXT["audio"]
    assert "ছবি" in media.RESEND_TEXT["image"]


class _FakeSession:
    def __init__(self, rows):
        self._rows = rows

    async def scalars(self, _stmt):
        return list(reversed(self._rows))


async def test_history_puts_parts_on_latest_only():
    convo = Conversation()
    older = Message(seq=1, direction=Direction.IN, sender=Sender.CUSTOMER,
                    text="", kind="image",
                    attachments=[{"kind": "image", "url": "u", "mime": ""}])
    latest = Message(seq=2, direction=Direction.IN, sender=Sender.CUSTOMER,
                     text="", kind="audio",
                     attachments=[{"kind": "audio", "url": "u", "mime": ""}])
    parts = [media.content_part("audio", b"v", "audio/mp4")]
    history = await _history(
        _FakeSession([older, latest]), convo,
        media_seq=2, media_parts=parts,
        media_note=media.media_instruction(["audio"]))
    assert history[0] == {"role": "user", "content": "[customer sent: image]"}
    assert history[1]["role"] == "user"
    assert history[1]["content"][0]["type"] == "text"
    assert "voice note" in history[1]["content"][0]["text"]
    assert history[1]["content"][1]["type"] == "input_audio"
