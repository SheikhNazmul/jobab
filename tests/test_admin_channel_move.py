"""Platform-owner channel move/disconnect: auth guard + move logic."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.modules.admin.router import router as admin_router
from app.modules.channels import service
from app.modules.channels.models import Channel, ChannelType
from app.modules.users.deps import require_admin


@pytest.fixture(autouse=True)
def _schema():
    yield


def _route(path, method):
    for r in admin_router.routes:
        if getattr(r, "path", "") == path and method in getattr(r, "methods", set()):
            return r
    raise AssertionError(path)


@pytest.mark.parametrize("path,method", [
    ("/api/admin/shops/{shop_id}/channels", "GET"),
    ("/api/admin/channels/{channel_id}/move", "POST"),
    ("/api/admin/channels/{channel_id}/disconnect", "POST"),
])
def test_channel_admin_routes_require_platform_admin(path, method):
    route = _route(path, method)
    calls = [d.call for d in route.dependant.dependencies]
    assert require_admin in calls


def _channel(shop_id, type_, external_id, config=None):
    ch = Channel(shop_id=shop_id, type=type_, external_id=external_id,
                 name=external_id, token_encrypted="enc", config=config or {})
    ch.id = uuid.uuid4()
    ch.is_active = True
    return ch


def _session_returning(rows):
    session = AsyncMock()
    session.scalars = AsyncMock(return_value=rows)
    session.scalar = AsyncMock(return_value=None)
    session.execute = AsyncMock()
    session.flush = AsyncMock()
    return session


async def test_move_page_moves_linked_instagram_and_chats():
    src, dst = uuid.uuid4(), uuid.uuid4()
    page = _channel(src, ChannelType.MESSENGER, "page-1")
    ig = _channel(src, ChannelType.INSTAGRAM, "ig-1", {"page_id": "page-1"})
    other_ig = _channel(src, ChannelType.INSTAGRAM, "ig-2", {"page_id": "page-9"})
    session = _session_returning([ig, other_ig])

    group = await service.move_channel_group(session, page, dst)

    assert {c.external_id for c in group} == {"page-1", "ig-1"}
    assert page.shop_id == dst and ig.shop_id == dst
    assert other_ig.shop_id == src
    assert page.token_encrypted == "enc"  # token preserved
    # conversations + contacts updated for both moved channels
    assert session.execute.await_count == 4


async def test_disconnect_parks_external_id_and_clears_token():
    src = uuid.uuid4()
    page = _channel(src, ChannelType.MESSENGER, "page-1")
    ig = _channel(src, ChannelType.INSTAGRAM, "ig-1", {"page_id": "page-1"})
    session = _session_returning([ig])

    group = await service.disconnect_channel_group(session, page)

    assert len(group) == 2
    for ch in group:
        assert ch.is_active is False
        assert ch.token_encrypted == ""
        assert ch.external_id.startswith("disconnected:")
        assert ch.shop_id == src  # history stays with the shop


def test_admin_channel_row_never_exposes_token():
    from app.modules.admin.router import _channel_row

    row = _channel_row(SimpleNamespace(
        id=uuid.uuid4(), type=ChannelType.MESSENGER, name="P",
        external_id="page-1", is_active=True, shop_id=uuid.uuid4(),
        token_encrypted="secret"))
    assert "token" not in str(row).lower() or "secret" not in str(row)
    assert "secret" not in str(row)
