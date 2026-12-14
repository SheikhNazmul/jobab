"""The shared inbox: conversations, their messages, human takeover and the
dashboard's live event stream.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.core.errors import NotFound
from app.core.events import sse_stream
from app.core.utils import clean_text
from app.db.session import SessionDep
from app.modules.channels import service as channels
from app.modules.channels.adapters import deliver_reply
from app.modules.inbox import service as inbox
from app.modules.inbox.models import (
    Contact,
    Conversation,
    ConversationStatus,
    Direction,
    Message,
    Sender,
)
from app.modules.shops.models import Shop
from app.modules.shops.schemas import ShopSettings
from app.modules.users.deps import AuthContext, StaffDep, auth_for_stream

router = APIRouter(prefix="/api", tags=["inbox"])


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class AiToggleIn(BaseModel):
    enabled: bool


class AssignIn(BaseModel):
    user_id: uuid.UUID | None = None


class LabelsIn(BaseModel):
    labels: list[str] = Field(default_factory=list, max_length=12)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


async def _load(session: SessionDep, auth: AuthContext, convo_id: uuid.UUID):
    row = (
        await session.execute(
            select(Conversation, Contact, channels.Channel)
            .join(Contact, Contact.id == Conversation.contact_id)
            .join(channels.Channel, channels.Channel.id == Conversation.channel_id)
            .where(Conversation.id == convo_id, Conversation.shop_id == auth.shop.id)
        )
    ).first()
    if row is None:
        raise NotFound("That conversation was not found.")
    return row


@router.get("/conversations")
async def list_conversations(
    auth: StaffDep,
    session: SessionDep,
    filter: Literal["all", "open", "closed", "needs_human", "unread",
                    "unreplied", "orders", "tickets", "resolved", "archived"] = "all",
    channel: Literal["", "messenger", "instagram", "whatsapp", "whatsapp-demo", "webchat"] = "",
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=40, ge=1, le=100),
):
    stmt = (
        select(Conversation, Contact, channels.Channel)
        .join(Contact, Contact.id == Conversation.contact_id)
        .join(channels.Channel, channels.Channel.id == Conversation.channel_id)
        .where(Conversation.shop_id == auth.shop.id)
    )
    cond = inbox.filter_condition(filter)
    if cond is not None:
        stmt = stmt.where(cond)
    if channel:
        from app.modules.channels.models import ChannelType

        stmt = stmt.where(channels.Channel.type == ChannelType(channel))
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Contact.name.ilike(like) | Contact.phone.ilike(like)
                          | Conversation.last_preview.ilike(like))
    stmt = stmt.order_by(Conversation.last_message_at.desc()).limit(limit)
    rows = await session.execute(stmt)
    counts = (await session.execute(inbox.counts_statement(auth.shop.id))).one()
    return {"items": [inbox.conversation_dict(c, ct, ch) for c, ct, ch in rows],
            "counts": {name: getattr(counts, name) for name in inbox.INBOX_FILTERS}}


@router.get("/conversations/{convo_id}")
async def get_conversation(convo_id: uuid.UUID, auth: StaffDep, session: SessionDep):
    convo, contact, channel = await _load(session, auth, convo_id)
    return inbox.conversation_dict(convo, contact, channel)


@router.get("/conversations/{convo_id}/messages")
async def get_messages(
    convo_id: uuid.UUID,
    auth: StaffDep,
    session: SessionDep,
    before_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=60, ge=1, le=100),
):
    await _load(session, auth, convo_id)
    stmt = select(Message).where(Message.conversation_id == convo_id)
    if before_seq:
        stmt = stmt.where(Message.seq < before_seq)
    rows = await session.scalars(stmt.order_by(Message.seq.desc()).limit(limit))
    messages = [inbox.message_dict(m) for m in reversed(list(rows))]
    await inbox.mark_read(session, auth.shop.id, convo_id)
    return {"messages": messages}


@router.post("/conversations/{convo_id}/reply")
async def send_reply(convo_id: uuid.UUID, body: ReplyIn, auth: StaffDep, session: SessionDep):
    convo, contact, channel = await _load(session, auth, convo_id)
    settings_model = ShopSettings.model_validate((await session.get(Shop, auth.shop.id)).settings)

    message = await inbox.add_message(
        session, convo,
        direction=Direction.OUT, sender=Sender.AGENT, user_id=auth.user.id,
        text=clean_text(body.text, 4000), status="queued",
    )
    # A person has spoken, so the AI stays quiet for a while and the chat is no
    # longer waiting on a human.
    inbox.pause_ai(convo, settings_model.ai.pause_minutes)
    convo.needs_human = False
    convo.needs_human_reason = ""
    convo.unread = 0
    token = channels.channel_token(channel)
    recipient = contact.external_id
    channel_type = channel.type
    channel_external_id = channel.external_id
    await session.commit()

    await deliver_reply(channel_type, channel_external_id, token, recipient, message.id)
    inbox.notify_shop(auth.shop.id, "message",
                      {"conversation_id": str(convo_id), "message": inbox.message_dict(message)})
    return {"ok": True, "message": inbox.message_dict(message)}


@router.post("/conversations/{convo_id}/ai")
async def toggle_ai(convo_id: uuid.UUID, body: AiToggleIn, auth: StaffDep, session: SessionDep):
    convo, _, _ = await _load(session, auth, convo_id)
    convo.ai_enabled = body.enabled
    if body.enabled:
        convo.ai_paused_until = None
        convo.needs_human = False
        convo.needs_human_reason = ""
    inbox.notify_shop(auth.shop.id, "conversation_update",
                      {"conversation_id": str(convo_id), "ai_enabled": body.enabled})
    return {"ok": True, "ai_enabled": convo.ai_enabled}


@router.post("/conversations/{convo_id}/resolve")
async def resolve(convo_id: uuid.UUID, auth: StaffDep, session: SessionDep):
    convo, _, _ = await _load(session, auth, convo_id)
    convo.needs_human = False
    convo.needs_human_reason = ""
    convo.unread = 0
    return {"ok": True}


@router.post("/conversations/{convo_id}/status")
async def set_status(
    convo_id: uuid.UUID,
    auth: StaffDep,
    session: SessionDep,
    status: Annotated[Literal["open", "closed"], Query()],
):
    convo, _, _ = await _load(session, auth, convo_id)
    convo.status = ConversationStatus(status)
    return {"ok": True, "status": convo.status.value}


@router.post("/conversations/{convo_id}/assign")
async def assign(convo_id: uuid.UUID, body: AssignIn, auth: StaffDep, session: SessionDep):
    convo, _, _ = await _load(session, auth, convo_id)
    if body.user_id is not None:
        from app.modules.shops.models import Membership

        member = await session.scalar(
            select(Membership).where(
                Membership.shop_id == auth.shop.id, Membership.user_id == body.user_id
            )
        )
        if member is None:
            raise NotFound("That team member is not on this shop.")
    convo.assigned_user_id = body.user_id
    return {"ok": True}


@router.post("/conversations/{convo_id}/read")
async def mark_read(convo_id: uuid.UUID, auth: StaffDep, session: SessionDep):
    await _load(session, auth, convo_id)
    await inbox.mark_read(session, auth.shop.id, convo_id)
    return {"ok": True}



@router.post("/conversations/{convo_id}/labels")
async def set_labels(convo_id: uuid.UUID, body: LabelsIn, auth: StaffDep, session: SessionDep):
    convo, _, _ = await _load(session, auth, convo_id)
    convo.labels = inbox.clean_labels(body.labels)
    return {"ok": True, "labels": convo.labels}


@router.post("/conversations/{convo_id}/archive")
async def archive(convo_id: uuid.UUID, auth: StaffDep, session: SessionDep,
                  archived: Annotated[bool, Query()] = True):
    convo, _, _ = await _load(session, auth, convo_id)
    labels = [x for x in (convo.labels or []) if x.lower() != "archived"]
    if archived:
        labels.append("archived")
        convo.status = ConversationStatus.CLOSED
    else:
        convo.status = ConversationStatus.OPEN
    convo.labels = labels
    return {"ok": True, "archived": archived, "labels": convo.labels}


@router.get("/conversations/{convo_id}/panel")
async def panel(convo_id: uuid.UUID, auth: StaffDep, session: SessionDep):
    """Right-hand panel: this customer's orders, tickets, notes, activity."""
    from app.modules.crm.models import Complaint
    from app.modules.orders.models import Order
    from app.modules.orders.service import order_dict

    convo, contact, _channel = await _load(session, auth, convo_id)
    mine = lambda model: or_(model.conversation_id == convo.id,  # noqa: E731
                             model.contact_id == contact.id)
    orders = list(await session.scalars(
        select(Order).where(Order.shop_id == auth.shop.id, mine(Order))
        .order_by(Order.created_at.desc()).limit(10)))
    complaints = list(await session.scalars(
        select(Complaint).where(Complaint.shop_id == auth.shop.id, mine(Complaint))
        .order_by(Complaint.created_at.desc()).limit(10)))
    notes = list(await session.scalars(
        select(Message).where(Message.conversation_id == convo.id,
                              Message.direction == Direction.INTERNAL)
        .order_by(Message.seq.desc()).limit(30)))
    activity = []
    for o in orders:
        activity.append({"label": f"Order {o.number}", "detail": o.status.value,
                         "at": o.created_at})
    for c in complaints:
        activity.append({"label": "Ticket", "detail": c.summary[:120], "at": c.created_at})
    for n in notes:
        activity.append({"label": "Note added", "detail": n.text[:120], "at": n.created_at})
    if convo.needs_human:
        activity.append({"label": "Needs a person",
                         "detail": convo.needs_human_reason, "at": convo.last_message_at})
    activity.sort(key=lambda a: a["at"], reverse=True)
    return {
        "orders": [order_dict(o) for o in orders],
        "complaints": [{"id": str(c.id), "summary": c.summary,
                        "status": c.status.value, "created_at": c.created_at}
                       for c in complaints],
        "notes": [inbox.message_dict(n) for n in notes],
        "activity": activity[:20],
    }


@router.post("/conversations/{convo_id}/notes")
async def add_note(convo_id: uuid.UUID, body: NoteIn, auth: StaffDep, session: SessionDep):
    convo, _, _ = await _load(session, auth, convo_id)
    note = await inbox.add_message(
        session, convo, direction=Direction.INTERNAL, sender=Sender.AGENT,
        user_id=auth.user.id, text=clean_text(body.text, 2000), kind="note",
        status="internal",
    )
    return {"ok": True, "note": inbox.message_dict(note)}


@router.post("/conversations/{convo_id}/summary")
async def summary(convo_id: uuid.UUID, auth: StaffDep, session: SessionDep):
    """Short AI summary of the chat; extractive fallback if LLM is down."""
    convo, contact, _channel = await _load(session, auth, convo_id)
    rows = list(await session.scalars(
        select(Message).where(Message.conversation_id == convo.id,
                              Message.direction != Direction.INTERNAL)
        .order_by(Message.seq.desc()).limit(30)))
    messages = list(reversed(rows))
    text = ""
    try:
        from app.modules.agent import llm

        transcript = "\n".join(
            f"{'Customer' if m.direction == Direction.IN else 'Shop'}: {m.text[:400]}"
            for m in messages if m.text.strip())
        result = await llm.chat([
            {"role": "system", "content": "Summarise this customer chat for the shop "
             "owner in 2-3 short sentences, in the customer's language. Mention what "
             "they want, order/payment status, and the next step. No invented facts."},
            {"role": "user", "content": transcript or "(no messages)"},
        ])
        text = (result["message"].get("content") or "").strip()
    except Exception:  # noqa: BLE001 - summary must never break the inbox
        text = ""
    return {"summary": text or inbox.fallback_summary(messages), "ai": bool(text)}

@router.get("/stream")
async def dashboard_stream(auth: Annotated[AuthContext, Depends(auth_for_stream)]):
    """Live events for the signed-in shop: new messages, orders, hand-offs."""
    return StreamingResponse(
        sse_stream(f"shop:{auth.shop.id}"),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
