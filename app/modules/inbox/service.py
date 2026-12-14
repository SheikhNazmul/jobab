"""Conversations and messages: the shared helpers the channels, the agent and
the dashboard all use to read and write a chat.

Nothing here sends anything to a customer. Sending belongs to the channel
adapters; this module only records what was said and keeps the conversation
row (preview, unread, timestamps, hand-off flags) in step.
"""

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import bus
from app.core.utils import utcnow
from app.modules.channels.models import Channel
from app.modules.crm.models import Complaint, ComplaintStatus
from app.modules.inbox.models import (
    Contact,
    Conversation,
    ConversationStatus,
    Direction,
    Message,
    Sender,
)
from app.modules.orders.models import Order


async def get_or_create_contact(
    session: AsyncSession,
    channel: Channel,
    external_id: str,
    *,
    name: str = "",
    phone: str = "",
    token_hash: str | None = None,
) -> Contact:
    """Finds the person on this channel, or creates them. Safe against two
    webhook deliveries racing: the insert ignores a duplicate and we re-read."""
    stmt = (
        insert(Contact)
        .values(
            shop_id=channel.shop_id,
            channel_id=channel.id,
            external_id=external_id,
            name=name[:160],
            phone=phone[:32],
            token_hash=token_hash,
        )
        .on_conflict_do_nothing(index_elements=["channel_id", "external_id"])
    )
    await session.execute(stmt)
    contact = await session.scalar(
        select(Contact).where(Contact.channel_id == channel.id, Contact.external_id == external_id)
    )
    assert contact is not None  # noqa: S101 - just inserted or already there
    changed = False
    if name and contact.name != name[:160]:
        contact.name, changed = name[:160], True
    if phone and not contact.phone:
        contact.phone, changed = phone[:32], True
    contact.last_seen_at = utcnow()
    if changed:
        await session.flush()
    return contact


async def get_or_create_conversation(session: AsyncSession, contact: Contact) -> Conversation:
    convo = await session.scalar(
        select(Conversation).where(Conversation.contact_id == contact.id)
    )
    if convo is None:
        convo = Conversation(
            shop_id=contact.shop_id,
            channel_id=contact.channel_id,
            contact_id=contact.id,
            last_message_at=utcnow(),
        )
        session.add(convo)
        await session.flush()
    return convo


def _preview(text: str, kind: str) -> str:
    return (text or f"[{kind}]").strip().replace("\n", " ")[:200]


async def add_message(
    session: AsyncSession,
    convo: Conversation,
    *,
    direction: Direction,
    sender: Sender,
    text: str = "",
    kind: str = "text",
    user_id: uuid.UUID | None = None,
    attachments: list[dict[str, Any]] | None = None,
    external_id: str | None = None,
    status: str | None = None,
    meta: dict[str, Any] | None = None,
) -> Message | None:
    """Records one message and updates the conversation. Returns None when the
    same platform message was already stored (a repeat webhook delivery)."""
    if external_id:
        exists = await session.scalar(
            select(Message.id).where(
                Message.conversation_id == convo.id, Message.external_id == external_id
            )
        )
        if exists:
            return None

    now = utcnow()
    message = Message(
        shop_id=convo.shop_id,
        conversation_id=convo.id,
        direction=direction,
        sender=sender,
        user_id=user_id,
        kind=kind,
        text=text,
        attachments=attachments or [],
        external_id=external_id,
        status=status or ("received" if direction == Direction.IN else "queued"),
        meta=meta or {},
        created_at=now,
    )
    session.add(message)

    if direction != Direction.INTERNAL:
        convo.last_message_at = now
        convo.last_preview = _preview(text, kind)
        if direction == Direction.IN:
            convo.unread += 1
            convo.last_customer_at = now
            if convo.status == ConversationStatus.CLOSED:
                convo.status = ConversationStatus.OPEN
    await session.flush()
    return message


async def mark_read(session: AsyncSession, shop_id: uuid.UUID, convo_id: uuid.UUID) -> None:
    await session.execute(
        update(Conversation)
        .where(Conversation.id == convo_id, Conversation.shop_id == shop_id)
        .values(unread=0)
    )


def pause_ai(convo: Conversation, minutes: int) -> None:
    """Keeps the AI quiet after a person replies, so the two never talk over
    each other. minutes <= 0 means do not pause."""
    convo.ai_paused_until = utcnow() + timedelta(minutes=minutes) if minutes > 0 else None


def ai_is_muted(convo: Conversation) -> bool:
    if not convo.ai_enabled:
        return True
    return bool(convo.ai_paused_until and convo.ai_paused_until > utcnow())


async def set_handoff(
    session: AsyncSession, convo: Conversation, reason: str, *, needs_human: bool = True
) -> None:
    convo.needs_human = needs_human
    convo.needs_human_reason = reason[:255] if needs_human else ""
    await session.flush()


def message_dict(message: Message) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "seq": message.seq,
        "direction": message.direction.value,
        "sender": message.sender.value,
        "kind": message.kind,
        "text": message.text,
        "attachments": message.attachments,
        "status": message.status,
        "error": message.error,
        "created_at": message.created_at,
    }


def conversation_dict(convo: Conversation, contact: Contact, channel: Channel) -> dict[str, Any]:
    return {
        "id": str(convo.id),
        "channel": {"id": str(channel.id), "type": channel.type.value, "name": channel.name},
        "contact": {
            "id": str(contact.id),
            "name": contact.name or "Customer",
            "profile_pic": contact.profile_pic or "",
            "phone": contact.phone,
            "address": contact.address,
        },
        "status": convo.status.value,
        "ai_enabled": convo.ai_enabled,
        "ai_muted": ai_is_muted(convo),
        "needs_human": convo.needs_human,
        "needs_human_reason": convo.needs_human_reason,
        "assigned_user_id": str(convo.assigned_user_id) if convo.assigned_user_id else None,
        "labels": convo.labels,
        "unread": convo.unread,
        "last_preview": convo.last_preview,
        "last_message_at": convo.last_message_at,
        "last_customer_at": convo.last_customer_at,
    }


def notify_shop(shop_id: uuid.UUID, name: str, data: dict[str, Any]) -> None:
    bus.publish(f"shop:{shop_id}", name, data)


def notify_conversation(convo_id: uuid.UUID, name: str, data: dict[str, Any]) -> None:
    bus.publish(f"conversation:{convo_id}", name, data)


# ---- smart inbox tabs (LazyChat-style) -------------------------------------
INBOX_FILTERS = ("all", "open", "closed", "needs_human", "unread",
                 "unreplied", "orders", "tickets", "resolved", "archived")


def _last_seq(direction: Direction):
    return (select(func.coalesce(func.max(Message.seq), 0))
            .where(Message.conversation_id == Conversation.id,
                   Message.direction == direction)
            .correlate(Conversation).scalar_subquery())


def filter_condition(name: str):
    """WHERE condition for one inbox tab, or None for 'all'."""
    if name == "all":
        return None
    if name == "open":
        return Conversation.status == ConversationStatus.OPEN
    if name == "closed":
        return Conversation.status == ConversationStatus.CLOSED
    if name == "needs_human":
        return Conversation.needs_human.is_(True)
    if name == "unread":
        return Conversation.unread > 0
    if name == "unreplied":
        # Open chat where the customer spoke last (or a person is needed):
        # newest inbound seq is after newest outbound seq.
        return (Conversation.status == ConversationStatus.OPEN) & or_(
            Conversation.needs_human.is_(True),
            _last_seq(Direction.IN) > _last_seq(Direction.OUT),
        )
    if name == "orders":
        return select(Order.id).where(
            Order.shop_id == Conversation.shop_id,
            or_(Order.conversation_id == Conversation.id,
                Order.contact_id == Conversation.contact_id),
        ).correlate(Conversation).exists()
    if name == "resolved":
        # Handled and closed, or a complaint that has been resolved.
        resolved_complaint = select(Complaint.id).where(
            Complaint.shop_id == Conversation.shop_id,
            Complaint.status == ComplaintStatus.RESOLVED,
            or_(Complaint.conversation_id == Conversation.id,
                Complaint.contact_id == Conversation.contact_id),
        ).correlate(Conversation).exists()
        return or_(
            (Conversation.status == ConversationStatus.CLOSED)
            & ~Conversation.labels.contains(["archived"]),
            resolved_complaint,
        )
    if name == "archived":
        return Conversation.labels.contains(["archived"])
    if name == "tickets":
        open_complaint = select(Complaint.id).where(
            Complaint.shop_id == Conversation.shop_id,
            Complaint.status == ComplaintStatus.OPEN,
            or_(Complaint.conversation_id == Conversation.id,
                Complaint.contact_id == Conversation.contact_id),
        ).correlate(Conversation).exists()
        return or_(
            open_complaint,
            Conversation.labels.contains(["complaint"]),
            Conversation.labels.contains(["ticket"]),
            Conversation.needs_human_reason.ilike("%complaint%"),
        )
    raise ValueError(f"unknown inbox filter: {name}")


def counts_statement(shop_id: uuid.UUID):
    """One row with a count per tab, for the filter-chip badges."""
    cols = []
    for name in INBOX_FILTERS:
        cond = filter_condition(name)
        q = select(func.count(Conversation.id)).where(Conversation.shop_id == shop_id)
        if cond is not None:
            q = q.where(cond)
        cols.append(q.scalar_subquery().label(name))
    return select(*cols)


def clean_labels(raw: list[str]) -> list[str]:
    """Normalise dashboard tags: trimmed, deduped, bounded."""
    out: list[str] = []
    for item in raw or []:
        label = " ".join(str(item).split())[:40]
        if label and label.lower() not in {x.lower() for x in out}:
            out.append(label)
        if len(out) >= 12:
            break
    return out


def fallback_summary(messages: list[Message]) -> str:
    """Extractive summary when no LLM is available: last customer asks."""
    asks = [m.text.strip() for m in messages
            if m.direction == Direction.IN and m.text.strip()][-3:]
    if not asks:
        return "No customer messages yet."
    return "Customer said: " + " · ".join(a[:160] for a in asks)
