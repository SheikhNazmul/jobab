"""Connecting and managing the shop's channels."""

import logging
import uuid
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.core.utils import client_ip
from app.db.session import SessionDep
from app.modules.channels import facebook_oauth
from app.modules.channels import service as channels
from app.modules.channels.models import ChannelType
from app.modules.shops.models import Role
from app.modules.shops.service import audit
from app.modules.users.deps import OwnerDep, load_auth

log = logging.getLogger("app.channels")

settings = get_settings()
router = APIRouter(prefix="/api/channels", tags=["channels"])


class MetaConnectIn(BaseModel):
    type: Literal["messenger", "instagram", "whatsapp"]
    external_id: str = Field(min_length=1, max_length=160)
    name: str = Field(default="", max_length=160)
    token: str = Field(min_length=10, max_length=600)


class ChannelPatch(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    is_active: bool | None = None
    token: str | None = Field(default=None, max_length=600)


@router.get("")
async def list_(auth: OwnerDep, session: SessionDep):
    rows = await channels.list_channels(session, auth.shop.id)
    return {"channels": [channels.channel_public(c) for c in rows]}


@router.get("/widget-code")
async def widget_code(auth: OwnerDep, session: SessionDep):
    channel = await channels.webchat_channel(session, auth.shop.id)
    if channel is None:
        raise NotFound("No website chat channel.")
    snippet = (
        f'<script src="{settings.base_url}/widget.js" '
        f'data-key="{channel.external_id}" defer></script>'
    )
    return {"key": channel.external_id, "snippet": snippet}


@router.post("/meta", status_code=201)
async def connect_meta(
    body: MetaConnectIn, request: Request, auth: OwnerDep, session: SessionDep
):
    channel = await channels.connect_meta_channel(
        session, auth.shop.id,
        type_=ChannelType(body.type), external_id=body.external_id.strip(),
        name=body.name or body.type.title(), token=body.token,
    )
    await audit(session, "channel.connected", shop_id=auth.shop.id, user_id=auth.user.id,
                target=body.type, detail={"external_id": body.external_id}, ip=client_ip(request))
    return channels.channel_public(channel)


# --- Connect Facebook Page (OAuth) --------------------------------------------


class FacebookConfirmIn(BaseModel):
    pending_id: str = Field(min_length=1, max_length=200)
    page_id: str = Field(min_length=1, max_length=160)


def _dashboard_redirect(**params: str) -> RedirectResponse:
    return RedirectResponse(f"/app?{urlencode(params)}", status_code=302)


@router.get("/facebook/start")
async def facebook_start(auth: OwnerDep):
    """Start URL for Facebook Login; the dashboard sends the owner there."""
    return {"url": facebook_oauth.start_url(auth.shop.id, auth.user.id)}


@router.get("/facebook/callback")
async def facebook_callback(request: Request, session: SessionDep,
                            code: str = "", state: str = "", error: str = ""):
    """Meta sends the owner back here. Every failure lands on the dashboard
    Channels view with a message, never a bare error page."""
    if error or not code:
        return _dashboard_redirect(fb_error="Facebook login was cancelled. Try again.")
    body = facebook_oauth.read_state(state)
    if body is None:
        return _dashboard_redirect(
            fb_error="That Facebook login link expired. Please connect again.")
    try:
        auth = await load_auth(session, request)
    except AppError:
        return _dashboard_redirect(fb_error="Please sign in, then connect your Page.")
    if (str(auth.shop.id) != body["shop"] or str(auth.user.id) != body["user"]
            or auth.role != Role.OWNER):
        return _dashboard_redirect(
            fb_error="That Facebook login does not match this shop. Please connect again.")
    if not facebook_oauth.configured():
        return _dashboard_redirect(
            fb_error="Facebook connect is not set up on this server yet.")
    try:
        pages = await facebook_oauth.fetch_pages(code)
    except AppError as exc:
        return _dashboard_redirect(fb_error=exc.message)
    if not pages:
        return _dashboard_redirect(
            fb_error="No Facebook Pages found on that account. "
                     "You need admin access to a Page to connect it.")
    pending_id = facebook_oauth.store_pending(auth.shop.id, auth.user.id, pages)
    return _dashboard_redirect(fb_pending=pending_id)


@router.get("/facebook/pending")
async def facebook_pending(pending_id: str, auth: OwnerDep):
    pages = facebook_oauth.pending_pages(pending_id, auth.shop.id, auth.user.id)
    if pages is None:
        raise NotFound("That Page selection expired. Please connect again.")
    return {"pages": pages}


@router.post("/facebook/confirm", status_code=201)
async def facebook_confirm(body: FacebookConfirmIn, request: Request,
                           auth: OwnerDep, session: SessionDep):
    page = facebook_oauth.take_page(body.pending_id, auth.shop.id, auth.user.id,
                                    body.page_id)
    if page is None:
        raise NotFound("That Page selection expired. Please connect again.")
    # connect_meta_channel subscribes the app to the Page best-effort.
    channel = await channels.connect_meta_channel(
        session, auth.shop.id, type_=ChannelType.MESSENGER,
        external_id=page["id"], name=page["name"], token=page["token"],
    )
    await audit(session, "channel.connected", shop_id=auth.shop.id, user_id=auth.user.id,
                target="messenger",
                detail={"external_id": page["id"], "via": "facebook_login"},
                ip=client_ip(request))
    # The Page's linked Instagram professional account comes along in the
    # same click (same Page token). Best-effort: no linked IG, a lookup
    # failure, or an IG already claimed by another shop must not undo the
    # Messenger connection above.
    instagram = None
    linked = await facebook_oauth.fetch_linked_instagram(page["id"], page["token"])
    if linked is not None:
        try:
            ig_channel = await channels.connect_meta_channel(
                session, auth.shop.id, type_=ChannelType.INSTAGRAM,
                external_id=linked["id"], name=linked["name"], token=page["token"],
                config={"page_id": page["id"], "username": linked["username"]},
            )
        except AppError as exc:
            log.warning("Linked Instagram not connected for page %s: %s",
                        page["id"], exc.code)
        else:
            instagram = channels.channel_public(ig_channel)
            await audit(session, "channel.connected", shop_id=auth.shop.id,
                        user_id=auth.user.id, target="instagram",
                        detail={"external_id": linked["id"], "via": "facebook_login",
                                "page_id": page["id"]},
                        ip=client_ip(request))
    return {**channels.channel_public(channel), "instagram": instagram}


class WahaConnectIn(BaseModel):
    name: str = Field(default="WhatsApp (WAHA demo)", max_length=160)
    session: str = Field(default="", max_length=80)


@router.get("/waha/status")
async def waha_status(auth: OwnerDep):
    """WAHA demo state for the Channels card (no key ever returned)."""
    from app.modules.channels.adapters import waha

    status = await waha.session_status(settings.WAHA_SESSION)
    return {**status, "session": settings.WAHA_SESSION,
            "webhook_url": f"{settings.base_url}/webhooks/waha"}


@router.post("/waha/start")
async def waha_start(auth: OwnerDep):
    from app.modules.channels.adapters import waha

    return await waha.start_session(settings.WAHA_SESSION)


@router.get("/waha/qr")
async def waha_qr(auth: OwnerDep):
    """QR image proxy: owner-only, no-store, WAHA key never reaches browser."""
    from app.modules.channels.adapters import waha

    got = await waha.fetch_qr(settings.WAHA_SESSION)
    if got is None:
        raise NotFound("No QR right now — session may already be connected. "
                       "Start the session, then refresh.")
    content, content_type = got
    return Response(content=content, media_type=content_type,
                    headers={"Cache-Control": "no-store"})


@router.post("/whatsapp-demo", status_code=201)
async def connect_waha(
    body: WahaConnectIn, request: Request, auth: OwnerDep, session: SessionDep
):
    """Connect the WAHA demo session to this shop. The WAHA API key stays in
    server env; the channel only records the session name."""
    session_name = (body.session or settings.WAHA_SESSION or "default").strip()
    channel = await channels.connect_meta_channel(
        session, auth.shop.id, type_=ChannelType.WHATSAPP_DEMO,
        external_id=session_name, name=body.name or "WhatsApp (WAHA demo)",
        token="",
    )
    await audit(session, "channel.connected", shop_id=auth.shop.id,
                user_id=auth.user.id, target="whatsapp-demo",
                detail={"external_id": session_name}, ip=client_ip(request))
    return channels.channel_public(channel)


@router.post("/{channel_id}/meta-subscribe")
async def meta_subscribe(
    channel_id: uuid.UUID, request: Request, auth: OwnerDep, session: SessionDep
):
    """Fix Messenger delivery: subscribe the app to the Page via Graph API
    using the stored Page token (the token never leaves the server)."""
    channel = await channels.get_channel(session, auth.shop.id, channel_id)
    if channel is None:
        raise NotFound("Channel not found.")
    if channel.type != ChannelType.MESSENGER:
        raise AppError("Only Facebook Messenger channels subscribe to a Page.",
                       code="not_messenger")
    result = await channels.subscribe_messenger(channel)
    await audit(session, "channel.meta_subscribe", shop_id=auth.shop.id,
                user_id=auth.user.id, target=channel.type.value,
                detail={"external_id": channel.external_id, "ok": result.get("ok")},
                ip=client_ip(request))
    return result


@router.patch("/{channel_id}")
async def patch(
    channel_id: uuid.UUID, body: ChannelPatch, request: Request,
    auth: OwnerDep, session: SessionDep,
):
    channel = await channels.get_channel(session, auth.shop.id, channel_id)
    if channel is None:
        raise NotFound("Channel not found.")
    if body.name is not None:
        channel.name = body.name[:160]
    if body.is_active is not None:
        channel.is_active = body.is_active
    if body.token:
        from app.core.security import encrypt_secret

        if channel.type == ChannelType.WEBCHAT:
            raise AppError("Website chat has no access token.", code="no_token")
        channel.token_encrypted = encrypt_secret(body.token)
    await session.flush()
    await audit(session, "channel.updated", shop_id=auth.shop.id, user_id=auth.user.id,
                target=channel.type.value,
                detail={"external_id": channel.external_id,
                        "token_rotated": bool(body.token),
                        "is_active": channel.is_active},
                ip=client_ip(request))
    if body.token and channel.type == ChannelType.MESSENGER:
        await channels.subscribe_messenger(channel)  # best-effort
    return channels.channel_public(channel)


@router.post("/{channel_id}/rotate-key")
async def rotate_key(channel_id: uuid.UUID, request: Request, auth: OwnerDep, session: SessionDep):
    channel = await channels.get_channel(session, auth.shop.id, channel_id)
    if channel is None or channel.type != ChannelType.WEBCHAT:
        raise NotFound("No such website chat channel.")
    channels.rotate_widget_key(channel)
    await session.flush()
    await audit(session, "channel.widget_key_rotated", shop_id=auth.shop.id,
                user_id=auth.user.id, ip=client_ip(request))
    return channels.channel_public(channel)


@router.delete("/{channel_id}")
async def delete(channel_id: uuid.UUID, request: Request, auth: OwnerDep, session: SessionDep):
    channel = await channels.get_channel(session, auth.shop.id, channel_id)
    if channel is None:
        raise NotFound("Channel not found.")
    if channel.type == ChannelType.WEBCHAT:
        raise AppError("The website chat channel cannot be removed.", code="keep_webchat")
    await audit(session, "channel.deleted", shop_id=auth.shop.id, user_id=auth.user.id,
                target=channel.type.value,
                detail={"external_id": channel.external_id}, ip=client_ip(request))
    await session.delete(channel)
    return {"ok": True}
