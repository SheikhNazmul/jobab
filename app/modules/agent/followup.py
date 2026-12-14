"""One gentle follow-up to a customer who asked but did not order.

Safety rules (all must hold):
- shop follow-up toggle on, conversation open, AI on, not needs-human;
- last customer message is `hours` old but still inside Meta's 24-hour
  messaging window (outside it we skip — no template/marketing sends);
- no order from this conversation/contact since that message;
- no follow-up already sent for this customer turn (message meta marker),
  and the customer has not replied since (that resets last_customer_at).
The text is the shop's fixed template — no LLM, no invented facts.
"""

import logging
from datetime import timedelta

from sqlalchemy import select

from app.core.utils import utcnow
from app.db.session import SessionLocal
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
from app.modules.orders.models import Order
from app.modules.shops.models import Shop
from app.modules.shops.schemas import ShopSettings
from app.modules.shops.service import shop_owner_approved

log = logging.getLogger("app.agent.followup")


def due(last_customer_at, now, hours: int) -> bool:
    if last_customer_at is None:
        return False
    age = now - last_customer_at
    return timedelta(hours=hours) <= age < timedelta(hours=24)


async def run_followups(limit: int = 50) -> int:
    now = utcnow()
    sent = 0
    async with SessionLocal() as session:
        convos = list(await session.scalars(
            select(Conversation).where(
                Conversation.status == ConversationStatus.OPEN,
                Conversation.ai_enabled.is_(True),
                Conversation.needs_human.is_(False),
                Conversation.last_customer_at.is_not(None),
                Conversation.last_customer_at >= now - timedelta(hours=24),
                Conversation.last_customer_at <= now - timedelta(hours=1),
            ).order_by(Conversation.last_customer_at).limit(limit)))
        jobs = []
        for convo in convos:
            shop = await session.get(Shop, convo.shop_id)
            if shop is None or not shop.is_active:
                continue
            if not await shop_owner_approved(session, shop.id):
                continue
            cfg = ShopSettings.model_validate(shop.settings or {}).followup
            if not cfg.enabled or not due(convo.last_customer_at, now, cfg.hours):
                continue
            ordered = await session.scalar(select(Order.id).where(
                Order.conversation_id == convo.id,
                Order.created_at >= convo.last_customer_at).limit(1))
            if ordered:
                continue
            already = await session.scalar(select(Message.id).where(
                Message.conversation_id == convo.id,
                Message.created_at >= convo.last_customer_at,
                Message.meta["followup"].as_boolean().is_(True)).limit(1))
            if already:
                continue
            channel = await channels.get_channel(session, convo.shop_id, convo.channel_id)
            contact = await session.get(Contact, convo.contact_id)
            if channel is None or contact is None or not channel.is_active:
                continue
            msg = await inbox.add_message(
                session, convo, direction=Direction.OUT, sender=Sender.AI,
                text=cfg.text, status="queued", meta={"followup": True})
            jobs.append((channel.type, channel.external_id,
                         channels.channel_token(channel), contact.external_id, msg.id))
            sent += 1
        await session.commit()
    for channel_type, ext_id, token, recipient, msg_id in jobs:
        await deliver_reply(channel_type, ext_id, token, recipient, msg_id)
    if sent:
        log.info("Follow-ups sent: %s", sent)
    return sent
