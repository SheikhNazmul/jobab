"""WordPress/WooCommerce plugin API (Jobab Connect).

The plugin authenticates with the shop's widget key (public, identifies the
shop) plus a plugin secret (private, generated in the dashboard Channels page,
stored only as a hash). Product push upserts into the catalogue; new Woo
orders are mirrored into Jobab orders, deduped by Woo order id.
"""

import hmac
from decimal import Decimal

from fastapi import APIRouter, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.errors import NotFound, Unauthorized
from app.core.ratelimit import enforce
from app.core.security import new_token, token_hash
from app.core.tasks import spawn
from app.core.utils import clean_text, client_ip
from app.db.session import SessionDep
from app.modules.catalog.schemas import ProductIn
from app.modules.catalog.service import refresh_embeddings, upsert_from_source
from app.modules.channels import service as channels
from app.modules.channels.models import Channel
from app.modules.orders.models import Order
from app.modules.shops.models import Shop
from app.modules.shops.service import audit
from app.modules.users.deps import ManagerDep

router = APIRouter(prefix="/api/plugin", tags=["plugin"])


async def _shop_for_plugin(session, key: str | None, secret: str | None) -> tuple[Channel, Shop]:
    if not key or not secret:
        raise Unauthorized("Missing Jobab key or plugin secret.")
    channel = await channels.find_by_widget_key(session, key)
    stored = (channel.config or {}).get("plugin_secret_hash", "") if channel else ""
    if channel is None or not channel.is_active or not stored or not hmac.compare_digest(
        stored, token_hash(secret)
    ):
        raise Unauthorized("Jobab key or plugin secret is not valid.")
    shop = await session.get(Shop, channel.shop_id)
    if shop is None:
        raise NotFound("Shop not found.")
    return channel, shop


@router.post("/secret")
async def make_plugin_secret(request: Request, auth: ManagerDep, session: SessionDep):
    """Dashboard: generate/rotate the plugin secret. Shown once."""
    channel = await channels.webchat_channel(session, auth.shop.id)
    if channel is None:
        raise NotFound("No website chat channel.")
    secret = "jps_" + new_token(24)
    channel.config = {**(channel.config or {}), "plugin_secret_hash": token_hash(secret)}
    await audit(session, "channel.plugin_secret_rotated", shop_id=auth.shop.id,
                user_id=auth.user.id, ip=client_ip(request))
    return {"widget_key": channel.external_id, "plugin_secret": secret}


@router.get("/ping")
async def ping(request: Request, session: SessionDep,
               x_jobab_key: str | None = Header(default=None),
               x_jobab_secret: str | None = Header(default=None)):
    enforce(f"plugin-ping:{client_ip(request)}", 60, 300)
    _, shop = await _shop_for_plugin(session, x_jobab_key, x_jobab_secret)
    return {"ok": True, "shop": shop.name}


class PluginProduct(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=255)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    compare_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    stock: int = Field(default=0, ge=0, le=1_000_000)
    track_stock: bool = True
    category: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=5000)
    image_url: str = Field(default="", max_length=500)
    url: str = Field(default="", max_length=500)
    is_active: bool = True


class PluginProductsIn(BaseModel):
    products: list[PluginProduct] = Field(max_length=200)


@router.post("/products")
async def push_products(body: PluginProductsIn, request: Request, session: SessionDep,
                        x_jobab_key: str | None = Header(default=None),
                        x_jobab_secret: str | None = Header(default=None)):
    enforce(f"plugin-products:{client_ip(request)}", 30, 300)
    _, shop = await _shop_for_plugin(session, x_jobab_key, x_jobab_secret)
    created = updated = 0
    for p in body.products:
        desc = p.description + (f"\n{p.url}" if p.url and p.url not in p.description else "")
        data = ProductIn(name=p.name, price=p.price, compare_price=p.compare_price,
                         stock=p.stock, track_stock=p.track_stock, category=p.category,
                         description=desc[:5000], image_url=p.image_url,
                         is_active=p.is_active)
        if await upsert_from_source(session, shop.id, "woocommerce-plugin", p.id, data):
            created += 1
        else:
            updated += 1
    await session.flush()
    spawn(refresh_embeddings(shop.id), "refresh-embeddings")
    return {"ok": True, "created": created, "updated": updated}


class PluginOrderItem(BaseModel):
    name: str = Field(max_length=255)
    quantity: int = Field(default=1, ge=1, le=10000)
    price: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)


class PluginOrderIn(BaseModel):
    id: str = Field(min_length=1, max_length=60)
    customer_name: str = Field(default="", max_length=160)
    phone: str = Field(default="", max_length=32)
    address: str = Field(default="", max_length=1000)
    total: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)
    delivery_charge: Decimal = Field(default=Decimal(0), ge=0, max_digits=12, decimal_places=2)
    items: list[PluginOrderItem] = Field(default_factory=list, max_length=100)


@router.post("/orders")
async def push_order(body: PluginOrderIn, request: Request, session: SessionDep,
                     x_jobab_key: str | None = Header(default=None),
                     x_jobab_secret: str | None = Header(default=None)):
    enforce(f"plugin-orders:{client_ip(request)}", 60, 300)
    _, shop = await _shop_for_plugin(session, x_jobab_key, x_jobab_secret)
    number = f"WOO-{body.id}"[:40]
    existing = await session.scalar(
        select(Order).where(Order.shop_id == shop.id, Order.number == number))
    if existing is not None:
        return {"ok": True, "duplicate": True, "number": number}
    items = [{"name": clean_text(i.name, 255), "quantity": i.quantity,
              "unit_price": str(i.price)} for i in body.items]
    subtotal = max(body.total - body.delivery_charge, Decimal(0))
    session.add(Order(
        shop_id=shop.id, number=number, channel_type="woocommerce",
        customer_name=clean_text(body.customer_name, 160),
        phone=clean_text(body.phone, 32), address=clean_text(body.address, 1000),
        items=items, subtotal=subtotal, delivery_charge=body.delivery_charge,
        total=body.total,
    ))
    await session.flush()
    return {"ok": True, "duplicate": False, "number": number}
