"""Platform admin: the operator's view across all shops.

Only the account whose email matches ADMIN_EMAIL may use these routes.
"""

import uuid
from datetime import timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from app.core.errors import Conflict, NotFound
from app.core.utils import client_ip, utcnow
from app.db.session import SessionDep
from app.modules.automation.models import UsageEvent
from app.modules.channels import service as channel_service
from app.modules.channels.models import Channel
from app.modules.orders.models import Order
from app.modules.shops.models import Membership, Role, Shop
from app.modules.shops.service import audit
from app.modules.users.deps import AdminDep
from app.modules.users.models import ApprovalStatus, User, UserSession

router = APIRouter(prefix="/api/admin", tags=["admin"])


class CreditsIn(BaseModel):
    amount: int = Field(ge=1, le=1_000_000)


class PlanIn(BaseModel):
    plan: str = Field(min_length=1, max_length=40)
    days: int | None = Field(default=None, ge=1, le=3650)
    credits: int | None = Field(default=None, ge=0, le=10_000_000)


@router.get("/shops")
async def list_shops(auth: AdminDep, session: SessionDep):
    owner = (
        select(Membership.shop_id, func.min(User.email).label("owner_email"))
        .join(User, User.id == Membership.user_id)
        .where(Membership.role == Role.OWNER)
        .group_by(Membership.shop_id)
        .subquery()
    )
    rows = await session.execute(
        select(Shop, owner.c.owner_email).outerjoin(owner, owner.c.shop_id == Shop.id)
        .order_by(Shop.created_at.desc())
    )
    return {
        "shops": [
            {
                "id": str(shop.id),
                "name": shop.name,
                "plan": shop.plan,
                "owner_email": email or "",
                "credits_total": shop.credits_total,
                "credits_used": shop.credits_used,
                "credits_left": max(shop.credits_total - shop.credits_used, 0),
                "period_ends_at": shop.period_ends_at,
                "is_active": shop.is_active,
                "created_at": shop.created_at,
            }
            for shop, email in rows
        ]
    }


@router.get("/overview")
async def overview(auth: AdminDep, session: SessionDep):
    since = utcnow() - timedelta(days=30)
    return {
        "shops": await session.scalar(select(func.count()).select_from(Shop)) or 0,
        "active_shops": await session.scalar(
            select(func.count()).select_from(Shop).where(Shop.is_active.is_(True))) or 0,
        "orders_30d": await session.scalar(
            select(func.count()).select_from(Order).where(Order.created_at >= since)) or 0,
        "pending_users": await session.scalar(
            select(func.count()).select_from(User).where(
                User.approval_status == ApprovalStatus.PENDING)) or 0,
        "ai_replies_30d": await session.scalar(
            select(func.count()).select_from(UsageEvent).where(
                UsageEvent.kind == "ai_reply", UsageEvent.created_at >= since)) or 0,
    }


async def _shop(session: SessionDep, shop_id: uuid.UUID) -> Shop:
    shop = await session.get(Shop, shop_id)
    if shop is None:
        raise NotFound("Shop not found.")
    return shop


@router.post("/shops/{shop_id}/credits")
async def add_credits(
    shop_id: uuid.UUID, body: CreditsIn, request: Request, auth: AdminDep, session: SessionDep
):
    shop = await _shop(session, shop_id)
    shop.credits_total += body.amount
    await audit(session, "admin.credits_added", shop_id=shop.id, user_id=auth.user.id,
                detail={"amount": body.amount}, ip=client_ip(request))
    return {"ok": True, "credits_total": shop.credits_total}


@router.post("/shops/{shop_id}/plan")
async def set_plan(
    shop_id: uuid.UUID, body: PlanIn, request: Request, auth: AdminDep, session: SessionDep
):
    shop = await _shop(session, shop_id)
    shop.plan = body.plan
    if body.days is not None:
        shop.period_ends_at = utcnow() + timedelta(days=body.days)
    if body.credits is not None:
        shop.credits_total = body.credits
        shop.credits_used = 0
    await audit(session, "admin.plan_changed", shop_id=shop.id, user_id=auth.user.id,
                detail={"plan": body.plan}, ip=client_ip(request))
    return {"ok": True, "plan": shop.plan, "period_ends_at": shop.period_ends_at}


class ActiveIn(BaseModel):
    is_active: bool


@router.post("/shops/{shop_id}/active")
async def set_active(
    shop_id: uuid.UUID, body: ActiveIn, request: Request, auth: AdminDep,
    session: SessionDep,
):
    """Platform admin only (AdminDep): activate/deactivate a client shop."""
    shop = await _shop(session, shop_id)
    shop.is_active = body.is_active
    await audit(session, "admin.shop_active_changed", shop_id=shop.id,
                user_id=auth.user.id, detail={"is_active": body.is_active},
                ip=client_ip(request))
    return {"ok": True, "is_active": shop.is_active}


@router.get("/pending-users")
async def pending_users(auth: AdminDep, session: SessionDep):
    """Signups waiting for the platform owner's decision, oldest first."""
    rows = await session.execute(
        select(User, Shop.name)
        .outerjoin(Membership, (Membership.user_id == User.id)
                   & (Membership.role == Role.OWNER))
        .outerjoin(Shop, Shop.id == Membership.shop_id)
        .where(User.approval_status == ApprovalStatus.PENDING)
        .order_by(User.created_at)
    )
    seen, users = set(), []
    for user, shop_name in rows:
        if user.id in seen:
            continue
        seen.add(user.id)
        users.append({
            "id": str(user.id), "name": user.name, "email": user.email,
            "shop_name": shop_name or "", "created_at": user.created_at,
        })
    return {"users": users}


async def _decide(session, user_id, status, auth, request):
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("User not found.")
    user.approval_status = status
    user.approval_decided_at = utcnow()
    user.approval_decided_by_id = auth.user.id
    if status == ApprovalStatus.REJECTED:
        # Blocked means blocked: every signed-in browser is signed out.
        await session.execute(
            delete(UserSession).where(UserSession.user_id == user.id))
    await audit(session, f"admin.user_{status.value}", user_id=auth.user.id,
                target=user.email, ip=client_ip(request))
    return {"ok": True, "approval_status": status.value}


@router.post("/users/{user_id}/approve")
async def approve_user(user_id: uuid.UUID, request: Request,
                       auth: AdminDep, session: SessionDep):
    return await _decide(session, user_id, ApprovalStatus.APPROVED, auth, request)


@router.post("/users/{user_id}/reject")
async def reject_user(user_id: uuid.UUID, request: Request,
                      auth: AdminDep, session: SessionDep):
    return await _decide(session, user_id, ApprovalStatus.REJECTED, auth, request)


# ---- channel move / disconnect (platform owner only) ---------------------



class MoveChannelIn(BaseModel):
    target_shop_id: uuid.UUID


def _channel_row(ch: Channel) -> dict:
    return {
        "id": str(ch.id), "type": ch.type.value, "name": ch.name,
        "external_id": ch.external_id, "is_active": ch.is_active,
        "shop_id": str(ch.shop_id),
    }


@router.get("/shops/{shop_id}/channels")
async def list_shop_channels(shop_id: uuid.UUID, auth: AdminDep, session: SessionDep):
    await _shop(session, shop_id)
    rows = await channel_service.list_channels(session, shop_id)
    return {"channels": [_channel_row(ch) for ch in rows]}


async def _channel(session: SessionDep, channel_id: uuid.UUID) -> Channel:
    ch = await session.get(Channel, channel_id)
    if ch is None:
        raise NotFound("Channel not found.")
    return ch


@router.post("/channels/{channel_id}/move")
async def move_channel(
    channel_id: uuid.UUID, body: MoveChannelIn, request: Request,
    auth: AdminDep, session: SessionDep,
):
    """Move a Page (+ linked Instagram) to another shop. AdminDep only."""
    ch = await _channel(session, channel_id)
    target = await _shop(session, body.target_shop_id)
    if ch.shop_id == target.id:
        raise Conflict("That channel is already in this shop.")
    source_shop_id = ch.shop_id
    group = await channel_service.move_channel_group(session, ch, target.id)
    await audit(
        session, "admin.channel_moved", shop_id=target.id,
        user_id=auth.user.id, target=ch.name or ch.external_id,
        detail={
            "from_shop_id": str(source_shop_id), "to_shop_id": str(target.id),
            "channels": [{"type": c.type.value, "external_id": c.external_id}
                         for c in group],
        },
        ip=client_ip(request),
    )
    return {"ok": True, "moved": [_channel_row(c) for c in group]}


@router.post("/channels/{channel_id}/disconnect")
async def disconnect_channel(
    channel_id: uuid.UUID, request: Request, auth: AdminDep, session: SessionDep,
):
    """Disconnect a Page (+ linked Instagram); history is kept. AdminDep only."""
    ch = await _channel(session, channel_id)
    group = await channel_service.disconnect_channel_group(session, ch)
    await audit(
        session, "admin.channel_disconnected", shop_id=ch.shop_id,
        user_id=auth.user.id, target=ch.name or ch.external_id,
        detail={"channels": [{"type": c.type.value} for c in group]},
        ip=client_ip(request),
    )
    return {"ok": True, "disconnected": [_channel_row(c) for c in group]}
