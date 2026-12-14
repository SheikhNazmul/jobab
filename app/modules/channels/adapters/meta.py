"""Facebook Messenger and Instagram.

Both use the same Page webhook shape and the same Send API, so one adapter
serves both. Replies to a customer message inside the 24-hour window use
messaging_type RESPONSE, which is the only type an automated reply needs.
"""

import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.http import http_client
from app.modules.channels.adapters.base import (
    InboundAttachment,
    InboundComment,
    InboundKind,
    InboundMessage,
    OutboundResult,
)
from app.modules.channels.models import ChannelType

log = logging.getLogger("app.channels.meta")
settings = get_settings()

_ATTACHMENT_KIND = {
    "image": InboundKind.IMAGE,
    "audio": InboundKind.AUDIO,
    "video": InboundKind.FILE,
    "file": InboundKind.FILE,
}


def _graph(path: str) -> str:
    return f"{settings.META_GRAPH_BASE}/{settings.META_GRAPH_VERSION}/{path}"


def _auth(token: str) -> dict[str, str]:
    """Token in a header, never the URL, so it cannot leak into logs."""
    return {"Authorization": f"Bearer {token}"}


async def send_text(token: str, recipient_id: str, text: str) -> OutboundResult:
    """Sends up to 2000 characters to one person. Longer replies are split."""
    chunks = _split(text, 1900)
    last = OutboundResult()
    for chunk in chunks:
        try:
            response = await http_client().post(
                _graph("me/messages"),
                headers=_auth(token),
                json={
                    "recipient": {"id": recipient_id},
                    "messaging_type": "RESPONSE",
                    "message": {"text": chunk},
                },
                timeout=20,
            )
        except httpx.HTTPError as exc:
            log.warning("Messenger send failed: %s", type(exc).__name__)
            return OutboundResult(ok=False, error="network")
        if response.status_code >= 300:
            log.warning("Messenger send rejected: HTTP %s %s", response.status_code,
                        response.text[:200])
            return OutboundResult(ok=False, error=f"http_{response.status_code}")
        last = OutboundResult(external_id=str(response.json().get("message_id", "")))
    return last


async def send_comment_reply(token: str, comment_id: str, text: str) -> OutboundResult:
    try:
        response = await http_client().post(
            _graph(f"{comment_id}/comments"),
            headers=_auth(token),
            json={"message": text[:800]},
            timeout=20,
        )
    except httpx.HTTPError:
        return OutboundResult(ok=False, error="network")
    if response.status_code >= 300:
        return OutboundResult(ok=False, error=f"http_{response.status_code}")
    return OutboundResult(external_id=str(response.json().get("id", "")))


async def send_ig_comment_reply(token: str, comment_id: str, text: str) -> OutboundResult:
    """Instagram comment reply: POST /{comment_id}/replies (needs
    instagram_manage_comments). Token in header, never logged."""
    try:
        response = await http_client().post(
            _graph(f"{comment_id}/replies"), headers=_auth(token),
            json={"message": text[:800]}, timeout=20)
    except httpx.HTTPError:
        return OutboundResult(ok=False, error="network")
    if response.status_code >= 300:
        log.warning("IG comment reply rejected: HTTP %s", response.status_code)
        return OutboundResult(ok=False, error=f"http_{response.status_code}")
    return OutboundResult(external_id=str(response.json().get("id", "")))


async def send_private_reply(token: str, comment_id: str, text: str) -> OutboundResult:
    """A one-time private message to someone who commented on a post."""
    try:
        response = await http_client().post(
            _graph("me/messages"),
            headers=_auth(token),
            json={"recipient": {"comment_id": comment_id}, "message": {"text": text[:1900]}},
            timeout=20,
        )
    except httpx.HTTPError:
        return OutboundResult(ok=False, error="network")
    if response.status_code >= 300:
        return OutboundResult(ok=False, error=f"http_{response.status_code}")
    return OutboundResult(external_id=str(response.json().get("message_id", "")))


SUBSCRIBED_FIELDS = "messages,messaging_postbacks,feed"


async def subscribe_page(token: str, page_id: str) -> dict[str, Any]:
    """Subscribes this app to the Page's webhooks using the Page token.

    Meta's dashboard toggles do not always create the subscription; the
    Graph call is what actually makes Messenger deliver messages. Returns
    the Graph responses (never the token) so the dashboard can show them.
    """
    url = _graph(f"{page_id}/subscribed_apps")
    result: dict[str, Any] = {"page_id": page_id, "fields": SUBSCRIBED_FIELDS}
    try:
        before = await http_client().get(
            url, headers=_auth(token), timeout=20
        )
        result["before"] = _graph_json(before)
        posted = await http_client().post(
            url,
            params={"subscribed_fields": SUBSCRIBED_FIELDS}, headers=_auth(token),
            timeout=20,
        )
        result["subscribe"] = _graph_json(posted)
        result["ok"] = posted.status_code < 300 and bool(
            result["subscribe"].get("success", True)
        )
        after = await http_client().get(
            url, headers=_auth(token), timeout=20
        )
        result["after"] = _graph_json(after)
    except httpx.HTTPError as exc:
        log.warning("Page subscribe failed: %s", type(exc).__name__)
        result["ok"] = False
        result["error"] = "Could not reach Meta. Try again."
    if not result.get("ok"):
        log.warning("Page subscribe rejected for page %s: %s", page_id,
                    str(result.get("subscribe"))[:200])
    return result


IG_SUBSCRIBED_FIELDS = "messages,comments"


async def subscribe_instagram(token: str, ig_id: str) -> dict[str, Any]:
    """Subscribes this app to the IG account's DM/comment webhooks
    (object=instagram) using the Page token. Best-effort, token never logged."""
    result: dict[str, Any] = {"ig_id": ig_id, "fields": IG_SUBSCRIBED_FIELDS}
    try:
        posted = await http_client().post(
            _graph(f"{ig_id}/subscribed_apps"),
            params={"subscribed_fields": IG_SUBSCRIBED_FIELDS},
            headers=_auth(token), timeout=20,
        )
        result["subscribe"] = _graph_json(posted)
        result["ok"] = posted.status_code < 300 and bool(
            result["subscribe"].get("success", True))
    except httpx.HTTPError as exc:
        log.warning("Instagram subscribe failed: %s", type(exc).__name__)
        result["ok"] = False
        result["error"] = "Could not reach Meta. Try again."
    if not result.get("ok"):
        log.warning("Instagram subscribe rejected for %s: %s", ig_id,
                    str(result.get("subscribe"))[:200])
    return result


def _graph_json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        data = {"raw": response.text[:300]}
    if isinstance(data, dict):
        return {"status": response.status_code, **data}
    return {"status": response.status_code, "data": data}


async def fetch_profile(
    token: str, user_id: str, channel_type: ChannelType = ChannelType.MESSENGER
) -> dict[str, str]:
    """Real name + picture for a Messenger PSID / Instagram user, via the
    stored Page token. Webhooks carry only the id, so without this the
    dashboard can only show "Customer". Permission errors (e.g. missing
    pages_messaging / instagram_manage_messages advanced access) return
    empty fields — the caller keeps the fallback and retries later."""
    if channel_type == ChannelType.INSTAGRAM:
        fields = "name,username,profile_pic"
    else:
        fields = "first_name,last_name,profile_pic"
    try:
        response = await http_client().get(
            _graph(user_id), params={"fields": fields}, headers=_auth(token), timeout=15
        )
    except httpx.HTTPError as exc:
        log.warning("Profile fetch failed: %s", type(exc).__name__)
        return {"name": "", "profile_pic": ""}
    if response.status_code >= 300:
        # Status only: the body can echo ids; the token is never logged.
        log.warning("Profile fetch rejected: HTTP %s", response.status_code)
        return {"name": "", "profile_pic": ""}
    try:
        data = response.json()
    except ValueError:
        return {"name": "", "profile_pic": ""}
    if not isinstance(data, dict):
        return {"name": "", "profile_pic": ""}
    name = " ".join(
        str(data.get(k) or "").strip()
        for k in ("first_name", "last_name")
    ).strip()
    if not name:
        name = str(data.get("name") or "").strip()
    if not name and data.get("username"):
        name = "@" + str(data["username"]).strip().lstrip("@")
    pic = data.get("profile_pic") or ""
    if isinstance(pic, dict):  # some shapes nest {data: {url: ...}}
        pic = (pic.get("data") or {}).get("url", "")
    return {"name": name[:160], "profile_pic": str(pic)[:1000]}


async def fetch_profile_name(token: str, user_id: str) -> str:
    return (await fetch_profile(token, user_id))["name"]


def parse_messages(entry_type: ChannelType, body: dict[str, Any]) -> list[InboundMessage]:
    """Reads a Messenger or Instagram webhook into normalised messages.

    Echoes, delivery receipts and read receipts are ignored; only real
    inbound messages come back.
    """
    messages: list[InboundMessage] = []
    for entry in body.get("entry", []):
        page_id = str(entry.get("id", ""))
        for event in entry.get("messaging", []):
            message = event.get("message")
            if not message or message.get("is_echo"):
                continue
            sender = str(event.get("sender", {}).get("id", ""))
            if not sender:
                continue
            attachments = []
            kind = InboundKind.TEXT
            for item in message.get("attachments", []) or []:
                a_kind = _ATTACHMENT_KIND.get(item.get("type", ""), InboundKind.OTHER)
                url = (item.get("payload") or {}).get("url", "")
                attachments.append(InboundAttachment(kind=a_kind, url=url))
                if kind == InboundKind.TEXT:
                    kind = a_kind
            messages.append(
                InboundMessage(
                    channel_external_id=page_id,
                    sender_id=sender,
                    external_id=str(message.get("mid", "")),
                    text=str(message.get("text", "")),
                    kind=kind,
                    attachments=attachments,
                    timestamp=int(event.get("timestamp", 0)),
                    raw=event,
                )
            )
    return messages


def parse_comments(body: dict[str, Any]) -> list[InboundComment]:
    """Reads `feed`/`comments` change events into normalised comments."""
    comments: list[InboundComment] = []
    for entry in body.get("entry", []):
        page_id = str(entry.get("id", ""))
        for change in entry.get("changes", []):
            value = change.get("value", {}) or {}
            if change.get("field") not in ("feed", "comments"):
                continue
            if value.get("item") not in ("comment", None) or value.get("verb") not in ("add", None):
                continue
            comment_id = str(value.get("comment_id") or value.get("id") or "")
            text = str(value.get("message") or value.get("text") or "")
            if not comment_id or not text:
                continue
            author = value.get("from", {}) or {}
            comments.append(
                InboundComment(
                    channel_external_id=page_id,
                    comment_id=comment_id,
                    post_id=str(value.get("post_id") or (value.get("media") or {}).get("id", "")),
                    author_id=str(author.get("id", "")),
                    author_name=str(author.get("name") or author.get("username", "")),
                    text=text,
                    raw=value,
                )
            )
    return comments


def _split(text: str, size: int) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text] if text else [""]
    parts, current = [], ""
    for line in text.split("\n"):
        if len(current) + len(line) + 1 > size and current:
            parts.append(current.strip())
            current = ""
        current += line + "\n"
    if current.strip():
        parts.append(current.strip())
    return parts or [text[:size]]
