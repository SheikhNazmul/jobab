"""WAHA (WhatsApp HTTP API) demo channel.

WAHA runs a real WhatsApp Web session in Docker; a spare number is linked by
scanning a QR code, WAHA posts `message` events to our webhook, and replies go
back through its REST API. This is for demo/testing only: it is not the
official WhatsApp Business Platform, so the number can be restricted by
WhatsApp — never link a shop's main number.

Config (server env only, key never leaves the server):
  WAHA_BASE_URL  e.g. https://waha.example.com  (no trailing slash needed)
  WAHA_API_KEY   WAHA's X-Api-Key; also required on inbound webhooks
  WAHA_SESSION   session name, default "default"
"""

import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.http import http_client
from app.modules.channels.adapters.base import (
    InboundAttachment,
    InboundKind,
    InboundMessage,
    OutboundResult,
)

log = logging.getLogger("app.channels.waha")
settings = get_settings()


def configured() -> bool:
    return bool(settings.WAHA_BASE_URL.strip())


def _base() -> str:
    return settings.WAHA_BASE_URL.strip().rstrip("/")


def _headers() -> dict[str, str]:
    key = settings.WAHA_API_KEY.get_secret_value()
    return {"X-Api-Key": key} if key else {}


def parse_event(body: dict[str, Any]) -> list[InboundMessage]:
    """Reads one WAHA webhook event. Only customer 1:1 messages count:
    our own sends (fromMe), groups, status broadcasts and other event types
    produce nothing."""
    if body.get("event") != "message":
        return []
    session = str(body.get("session") or settings.WAHA_SESSION or "default")
    payload = body.get("payload") or {}
    if payload.get("fromMe"):
        return []
    chat_id = str(payload.get("from") or "")
    if not chat_id.endswith("@c.us"):
        return []  # groups (@g.us), status@broadcast, newsletters: skip
    phone = chat_id.removesuffix("@c.us")
    text = str(payload.get("body") or "")
    kind = InboundKind.TEXT
    attachments: list[InboundAttachment] = []
    media = payload.get("media") or {}
    if payload.get("hasMedia") or media:
        mime = str(media.get("mimetype") or "")
        if mime.startswith("image/"):
            kind = InboundKind.IMAGE
        elif mime.startswith("audio/"):
            kind = InboundKind.AUDIO
        else:
            kind = InboundKind.FILE
        # WAHA media URLs sit behind its API key, so the generic media
        # downloader cannot fetch them; keep the caption/text and let the
        # agent ask for details instead of guessing from an unseen file.
        attachments.append(InboundAttachment(kind=kind, url="", mime=mime))
    data = payload.get("_data") or {}
    name = str(payload.get("notifyName") or data.get("notifyName") or "")
    try:
        timestamp = int(payload.get("timestamp") or 0)
    except (TypeError, ValueError):
        timestamp = 0
    return [InboundMessage(
        channel_external_id=session,
        sender_id=chat_id,
        external_id=str(payload.get("id") or ""),
        text=text,
        kind=kind,
        attachments=attachments,
        sender_name=name,
        sender_phone=phone,
        timestamp=timestamp,
        raw=payload,
    )]


async def send_text(session: str, chat_id: str, text: str) -> OutboundResult:
    if not configured():
        return OutboundResult(ok=False, error="waha_not_configured")
    if not chat_id.endswith("@c.us"):
        chat_id = f"{chat_id.lstrip('+')}@c.us"
    try:
        response = await http_client().post(
            f"{_base()}/api/sendText",
            headers=_headers(),
            json={
                "session": session or settings.WAHA_SESSION or "default",
                "chatId": chat_id,
                "text": text[:4000],
            },
            timeout=20,
        )
    except httpx.HTTPError as exc:
        log.warning("WAHA send failed: %s", type(exc).__name__)
        return OutboundResult(ok=False, error="network")
    if response.status_code >= 300:
        log.warning("WAHA send rejected: HTTP %s", response.status_code)
        return OutboundResult(ok=False, error=f"http_{response.status_code}")
    try:
        data = response.json()
    except ValueError:
        data = {}
    message_id = str(data.get("id") or (data.get("key") or {}).get("id") or "")
    return OutboundResult(external_id=message_id)


async def session_status(session: str) -> dict[str, Any]:
    """Best-effort WAHA session state for the dashboard card."""
    if not configured():
        return {"configured": False, "status": "not_configured"}
    name = session or settings.WAHA_SESSION or "default"
    try:
        response = await http_client().get(
            f"{_base()}/api/sessions/{name}", headers=_headers(), timeout=10)
    except httpx.HTTPError:
        return {"configured": True, "status": "unreachable"}
    if response.status_code >= 300:
        return {"configured": True, "status": f"http_{response.status_code}"}
    try:
        data = response.json()
    except ValueError:
        data = {}
    return {"configured": True, "status": str(data.get("status") or "unknown"),
            "me": str((data.get("me") or {}).get("id") or "")}


async def start_session(session: str) -> dict[str, Any]:
    """Starts (or creates+starts) the WAHA session so a QR can be scanned."""
    if not configured():
        return {"configured": False, "status": "not_configured"}
    name = session or settings.WAHA_SESSION or "default"
    try:
        response = await http_client().post(
            f"{_base()}/api/sessions/{name}/start", headers=_headers(), timeout=15)
        if response.status_code == 404:
            response = await http_client().post(
                f"{_base()}/api/sessions/start", headers=_headers(),
                json={"name": name}, timeout=15)
    except httpx.HTTPError:
        return {"configured": True, "status": "unreachable"}
    if response.status_code >= 300:
        return {"configured": True, "status": f"http_{response.status_code}"}
    return await session_status(name)


async def fetch_qr(session: str) -> tuple[bytes, str] | None:
    """QR image bytes for linking the spare number, or None when the session
    is already working / WAHA has no QR to show. The API key stays server-side;
    the dashboard only ever sees the image through our authenticated proxy."""
    if not configured():
        return None
    name = session or settings.WAHA_SESSION or "default"
    for path in (f"/api/sessions/{name}/auth/qr", f"/api/{name}/auth/qr"):
        try:
            response = await http_client().get(
                f"{_base()}{path}", headers=_headers(),
                params={"format": "image"}, timeout=15)
        except httpx.HTTPError:
            return None
        content_type = response.headers.get("content-type", "")
        if response.status_code < 300 and content_type.startswith("image/") \
                and response.content:
            return response.content, content_type.split(";")[0]
        if response.status_code not in (404, 405):
            return None
    return None
