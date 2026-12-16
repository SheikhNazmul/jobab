"""Channels: the connected places customers write from, and the access tokens
used to answer them. Tokens are encrypted at rest and never leave the server.
"""

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_secret, encrypt_secret, mask_secret, new_token
from app.modules.channels.models import Channel, ChannelType

# Channels customers reach from outside. Website chat is created automatically
# and needs no token.
META_TYPES = (ChannelType.MESSENGER, ChannelType.INSTAGRAM, ChannelType.WHATSAPP)

log = logging.getLogger("app.channels")


async def list_channels(session: AsyncSession, shop_id: uuid.UUID) -> list[Channel]:
    rows = await session.scalars(
        select(Channel).where(Channel.shop_id == shop_id).order_by(Channel.created_at)
    )
    return list(rows)


async def get_channel(
    session: AsyncSession, shop_id: uuid.UUID, channel_id: uuid.UUID
) -> Channel | None:
    return await session.scalar(
        select(Channel).where(Channel.id == channel_id, Channel.shop_id == shop_id)
    )


async def find_by_external(
    session: AsyncSession, type_: ChannelType, external_id: str
) -> Channel | None:
    return await session.scalar(
        select(Channel).where(Channel.type == type_, Channel.external_id == external_id)
    )


async def webchat_channel(session: AsyncSession, shop_id: uuid.UUID) -> Channel | None:
    return await session.scalar(
        select(Channel).where(
            Channel.shop_id == shop_id, Channel.type == ChannelType.WEBCHAT
        )
    )


async def find_by_widget_key(session: AsyncSession, key: str) -> Channel | None:
    return await session.scalar(
        select(Channel).where(
            Channel.type == ChannelType.WEBCHAT, Channel.external_id == key
        )
    )


def channel_token(channel: Channel) -> str:
    return decrypt_secret(channel.token_encrypted) if channel.token_encrypted else ""


async def connect_meta_channel(
    session: AsyncSession,
    shop_id: uuid.UUID,
    *,
    type_: ChannelType,
    external_id: str,
    name: str,
    token: str,
    config: dict[str, Any] | None = None,
) -> Channel:
    """Connects a Page, Instagram account or WhatsApp number, or re-connects
    one that was linked before (which rotates its token)."""
    existing = await find_by_external(session, type_, external_id)
    if existing is not None and existing.shop_id != shop_id:
        # The same Page cannot be claimed by two shops.
        from app.core.errors import Conflict

        raise Conflict("That account is already connected to another shop.")
    if existing is None:
        existing = Channel(shop_id=shop_id, type=type_, external_id=external_id)
        session.add(existing)
    existing.name = name[:160]
    existing.token_encrypted = encrypt_secret(token)
    existing.is_active = True
    if config:
        existing.config = {**existing.config, **config}
    await session.flush()
    if type_ == ChannelType.MESSENGER:
        # Best-effort: without this Graph subscription Meta never delivers
        # real Page messages, even when the dashboard toggles look on.
        result = await subscribe_messenger(existing)
        if not result.get("ok"):
            log.warning("Auto Page subscribe failed for %s", external_id)
    if type_ == ChannelType.INSTAGRAM:
        # Same for IG DMs/comments (object=instagram webhooks).
        result = await subscribe_instagram(existing)
        if not result.get("ok"):
            log.warning("Auto Instagram subscribe failed for %s", external_id)
    return existing


async def subscribe_messenger(channel: Channel) -> dict[str, Any]:
    """(Re)subscribes the app to this Page's webhooks with the stored token."""
    from app.modules.channels.adapters import meta

    token = channel_token(channel)
    if not token:
        return {"ok": False, "error": "This channel has no access token saved."}
    return await meta.subscribe_page(token, channel.external_id)


async def subscribe_instagram(channel: Channel) -> dict[str, Any]:
    """(Re)subscribes the app to this IG account's webhooks with the
    stored Page token."""
    from app.modules.channels.adapters import meta

    token = channel_token(channel)
    if not token:
        return {"ok": False, "error": "This channel has no access token saved."}
    return await meta.subscribe_instagram(token, channel.external_id)


def rotate_widget_key(channel: Channel) -> None:
    channel.external_id = f"wk_{new_token(18)}"


def channel_public(channel: Channel) -> dict[str, Any]:
    token = channel_token(channel)
    return {
        "id": str(channel.id),
        "type": channel.type.value,
        "name": channel.name,
        "external_id": channel.external_id,
        "is_active": channel.is_active,
        "has_token": bool(channel.token_encrypted),
        "token_mask": mask_secret(token),
        "config": {k: v for k, v in channel.config.items() if "secret" not in k},
        "created_at": channel.created_at,
    }


async def linked_channels(session: AsyncSession, channel: Channel) -> list[Channel]:
    """The Facebook Page + its linked Instagram move together.

    Instagram channels store their Page id in config["page_id"] at connect
    time; the Messenger channel's external_id is that Page id.
    """
    group = [channel]
    if channel.type == ChannelType.MESSENGER:
        rows = await session.scalars(
            select(Channel).where(
                Channel.shop_id == channel.shop_id,
                Channel.type == ChannelType.INSTAGRAM,
            )
        )
        group += [c for c in rows if str(c.config.get("page_id", "")) == channel.external_id]
    elif channel.type == ChannelType.INSTAGRAM:
        page_id = str(channel.config.get("page_id", ""))
        if page_id:
            page = await session.scalar(
                select(Channel).where(
                    Channel.shop_id == channel.shop_id,
                    Channel.type == ChannelType.MESSENGER,
                    Channel.external_id == page_id,
                )
            )
            if page is not None:
                group.append(page)
    return group


async def move_channel_group(
    session: AsyncSession, channel: Channel, target_shop_id: uuid.UUID
) -> list[Channel]:
    """Move a channel (Page + linked Instagram) to another shop.

    Tokens/config are preserved. Conversations and contacts follow the
    channel so the chats appear in the new shop's inbox; orders stay with
    the original shop (order numbers are unique per shop) and nothing is
    deleted.
    """
    from sqlalchemy import update

    from app.modules.inbox.models import Contact, Conversation

    group = await linked_channels(session, channel)
    for ch in group:
        ch.shop_id = target_shop_id
        await session.execute(
            update(Conversation)
            .where(Conversation.channel_id == ch.id)
            .values(shop_id=target_shop_id)
        )
        await session.execute(
            update(Contact)
            .where(Contact.channel_id == ch.id)
            .values(shop_id=target_shop_id)
        )
    await session.flush()
    return group


async def disconnect_channel_group(
    session: AsyncSession, channel: Channel
) -> list[Channel]:
    """Disconnect a channel group without deleting history.

    The row stays (conversations keep their channel), but the token is
    cleared and external_id is parked so the Page can be claimed again.
    """
    group = await linked_channels(session, channel)
    for ch in group:
        ch.is_active = False
        ch.token_encrypted = ""
        if not ch.external_id.startswith("disconnected:"):
            ch.external_id = f"disconnected:{ch.id}"
    await session.flush()
    return group
