"""Taking in a customer message, whichever channel it came from.

Both the Meta webhook worker and the website-chat endpoint call `ingest`. It
stores the message, tells the dashboard, and returns the conversation so the
caller can commit and then ask the agent to reply.
"""

import logging
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.utils import utcnow
from app.modules.agent import dispatch
from app.modules.channels import service as channels
from app.modules.channels.adapters import meta
from app.modules.channels.adapters.base import InboundMessage
from app.modules.channels.models import Channel, ChannelType
from app.modules.inbox import service as inbox
from app.modules.inbox.models import Contact, Conversation, Direction, Message, Sender

log = logging.getLogger("app.channels.ingest")

# Don't re-ask Meta on every message when the profile is already cached,
# or when it just failed (permission): retry at most once a day, which is
# also how existing unnamed contacts backfill on their next message.
PROFILE_RETRY = timedelta(hours=24)


async def enrich_contact_profile(
    session: AsyncSession, channel: Channel, contact: Contact
) -> None:
    """Fill a Messenger/IG contact's real name + picture from Graph.

    Best-effort: any failure leaves the contact as-is ("Customer" in the
    dashboard) and never blocks storing or answering the message."""
    if channel.type not in (ChannelType.MESSENGER, ChannelType.INSTAGRAM):
        return
    if contact.name and contact.profile_pic:
        return  # cached
    now = utcnow()
    if contact.profile_fetched_at and now - contact.profile_fetched_at < PROFILE_RETRY:
        return
    token = channels.channel_token(channel)
    if not token:
        return
    try:
        profile = await meta.fetch_profile(token, contact.external_id, channel.type)
    except Exception:  # noqa: BLE001 - profile is decoration, message is not
        log.warning("Profile enrich failed for channel %s", channel.id)
        return
    contact.profile_fetched_at = now
    if profile.get("name"):
        contact.name = profile["name"][:160]
    if profile.get("profile_pic"):
        contact.profile_pic = profile["profile_pic"]
    await session.flush()


async def ingest(
    session: AsyncSession, channel: Channel, inbound: InboundMessage
) -> tuple[Conversation, Message] | None:
    """Stores one inbound message. Returns (conversation, message), or None if
    it was a duplicate delivery already seen."""
    contact = await inbox.get_or_create_contact(
        session, channel, inbound.sender_id,
        name=inbound.sender_name, phone=inbound.sender_phone,
    )
    await enrich_contact_profile(session, channel, contact)
    convo = await inbox.get_or_create_conversation(session, contact)
    message = await inbox.add_message(
        session, convo,
        direction=Direction.IN, sender=Sender.CUSTOMER,
        text=inbound.text, kind=inbound.kind.value,
        attachments=[{"kind": a.kind.value, "url": a.url, "mime": a.mime}
                     for a in inbound.attachments],
        external_id=inbound.external_id or None,
    )
    if message is None:
        return None  # a repeat delivery of a message we already have
    return convo, message


def should_reply(convo: Conversation) -> bool:
    return convo.ai_enabled and not convo.needs_human and not inbox.ai_is_muted(convo)


def announce_and_schedule(convo: Conversation, message: Message) -> None:
    """After the caller commits: tell the dashboard and schedule the reply."""
    dispatch.publish_new_message(convo, message)
    if should_reply(convo):
        dispatch.schedule_reply(convo.id)
