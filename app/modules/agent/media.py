"""Voice-note and image understanding for customer attachments.

Messenger/Instagram webhooks carry a CDN URL for each attachment, not the
bytes. When the latest customer message has an audio or image attachment we
download it (Meta hosts only, size/type limits, timeout) and hand it to the
model as a multimodal content part on the same OpenAI-compatible endpoint
used for text:

- image: {"type": "image_url", "image_url": {"url": "data:<mime>;base64,..."}}
- audio: {"type": "input_audio", "input_audio": {"data": "<base64>",
  "format": "<subtype>"}}

That is the shape Gemini's OpenAI-compatibility endpoint documents for image
and audio understanding (all audio MIME types accepted as `format`). If the
provider rejects the parts, the runtime retries text-only, and if a download
fails outright the customer is politely asked to resend. Nothing here logs
URLs (they carry signed query strings) or attachment bytes.
"""

import base64
import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.http import META_MEDIA_HOSTS, assert_public_url, http_client

log = logging.getLogger("app.agent.media")
settings = get_settings()

# What we accept. Messenger voice notes arrive as audio/mp4 (m4a) or
# audio/aac; Instagram similar. Images are jpeg/png/webp in practice.
IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
AUDIO_MIMES = {
    "audio/mp4", "audio/x-m4a", "audio/m4a", "audio/aac", "audio/mpeg",
    "audio/mp3", "audio/ogg", "audio/opus", "audio/wav", "audio/x-wav",
    "audio/webm", "audio/amr", "audio/3gpp",
}
_EXT_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif",
    ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".aac": "audio/aac",
    ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".opus": "audio/opus",
    ".wav": "audio/wav", ".amr": "audio/amr",
}
# input_audio.format is the bare subtype; normalise the odd ones.
_AUDIO_FORMAT = {"mpeg": "mp3", "x-m4a": "mp4", "m4a": "mp4", "x-wav": "wav"}

MAX_REDIRECTS = 2


@dataclass
class PreparedMedia:
    """Multimodal parts for the latest message, plus per-attachment outcome."""

    parts: list[dict[str, Any]] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)  # kinds that made it in
    failed_kinds: list[str] = field(default_factory=list)
    # Updated copies of the message's attachment dicts, for storage.
    attachments: list[dict[str, Any]] = field(default_factory=list)


def _mime_for(kind: str, content_type: str, url: str) -> str:
    mime = (content_type or "").split(";")[0].strip().lower()
    allowed = IMAGE_MIMES if kind == "image" else AUDIO_MIMES
    if mime in allowed:
        return mime
    if mime not in ("", "application/octet-stream", "binary/octet-stream"):
        return ""  # a real but wrong type (text/html etc.) is not media
    # Meta sometimes serves application/octet-stream; fall back to the
    # extension, but only within the expected kind.
    path = urlsplit(url).path.lower()
    for ext, ext_mime in _EXT_MIME.items():
        if path.endswith(ext) and ext_mime in allowed:
            return ext_mime
    return ""


def content_part(kind: str, data: bytes, mime: str) -> dict[str, Any]:
    encoded = base64.b64encode(data).decode("ascii")
    if kind == "image":
        return {"type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{encoded}"}}
    subtype = mime.split("/", 1)[-1]
    return {"type": "input_audio",
            "input_audio": {"data": encoded,
                            "format": _AUDIO_FORMAT.get(subtype, subtype)}}


async def download(url: str, kind: str) -> tuple[bytes, str, str]:
    """Fetches one attachment. Returns (bytes, mime, error); error '' = ok.

    Errors are short codes for storage/logs: bad_url, http_<n>, too_large,
    unsupported_type, network. The URL itself is never logged.
    """
    limit = (settings.MEDIA_MAX_IMAGE_BYTES if kind == "image"
             else settings.MEDIA_MAX_AUDIO_BYTES)
    current = url
    for _hop in range(MAX_REDIRECTS + 1):
        try:
            await assert_public_url(current, host_suffixes=META_MEDIA_HOSTS)
        except AppError:
            return b"", "", "bad_url"
        try:
            async with http_client().stream(
                "GET", current, timeout=settings.MEDIA_DOWNLOAD_TIMEOUT_SECONDS
            ) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location", "")
                    if not location:
                        return b"", "", "bad_url"
                    current = str(httpx.URL(current).join(location))
                    continue
                if response.status_code >= 300:
                    return b"", "", f"http_{response.status_code}"
                mime = _mime_for(kind, response.headers.get("content-type", ""),
                                 current)
                if not mime:
                    return b"", "", "unsupported_type"
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > limit:
                    return b"", "", "too_large"
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes(65536):
                    total += len(chunk)
                    if total > limit:
                        return b"", "", "too_large"
                    chunks.append(chunk)
                if total == 0:
                    return b"", "", "empty"
                return b"".join(chunks), mime, ""
        except httpx.HTTPError as exc:
            log.warning("Attachment download failed: %s", type(exc).__name__)
            return b"", "", "network"
    return b"", "", "bad_url"


async def prepare(attachments: list[dict[str, Any]]) -> PreparedMedia:
    """Downloads the audio/image attachments of one message (capped)."""
    result = PreparedMedia()
    used = 0
    for item in attachments or []:
        entry = dict(item)
        kind = str(entry.get("kind", ""))
        url = str(entry.get("url", ""))
        # Only real CDN URLs (Messenger/IG). WhatsApp stores "wa:<media-id>"
        # which needs a Graph fetch with the channel token — not attempted
        # here, and not counted as a failure either.
        if (kind in ("audio", "image") and url.startswith("https://")
                and used < settings.MEDIA_MAX_ATTACHMENTS):
            used += 1
            data, mime, error = await download(url, kind)
            if error:
                entry["status"] = error
                result.failed_kinds.append(kind)
                log.info("Attachment %s not usable: %s", kind, error)
            else:
                entry.update(status="downloaded", mime=mime, size_bytes=len(data))
                result.parts.append(content_part(kind, data, mime))
                result.kinds.append(kind)
        result.attachments.append(entry)
    return result


def media_instruction(kinds: list[str]) -> str:
    """Text part that tells the model how to treat the attached media."""
    lines = []
    if "audio" in kinds:
        lines.append(
            "The customer sent a voice note (attached audio). Listen to it, "
            "understand what they want, and reply in TEXT in the same language "
            "they spoke — Bangla voice gets a Bangla text reply. If the audio "
            "is unclear or silent, politely ask them to send it again or type "
            "it. If they ask for a human, complain, or ask for a refund in "
            "the voice note, call handoff_to_human."
        )
    if "image" in kinds:
        lines.append(
            "The customer sent a photo (attached image). Look at it and work "
            "out which product it shows; use search_products with what you see "
            "(name, colour, type) to match it against this shop's catalogue "
            "before quoting any price or stock — never invent either. If the "
            "photo is blurry or you cannot identify the product, politely ask "
            "for a clearer photo (and the product name if they know it) "
            "instead of guessing. Reply in the customer's language."
        )
    return "\n".join(lines)


# Fixed replies when media cannot be fetched at all; no credit is spent,
# same as a guard redirect.
RESEND_TEXT = {
    "audio": (
        "দুঃখিত, আপনার ভয়েস মেসেজটি আমি শুনতে পারিনি। অনুগ্রহ করে আবার পাঠান "
        "অথবা লিখে জানান, আমি সাহায্য করছি। 🙏\n"
        "(Sorry, I could not hear that voice note — please resend it or type "
        "your message.)"
    ),
    "image": (
        "দুঃখিত, আপনার পাঠানো ছবিটি আমি দেখতে পারিনি। অনুগ্রহ করে আরেকবার "
        "পরিষ্কার ছবি পাঠান, তাহলে পণ্যটি চিনে দাম জানাতে পারব। 🙏\n"
        "(Sorry, I could not open that photo — please send a clearer one.)"
    ),
}
