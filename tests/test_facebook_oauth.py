"""Facebook Login "Connect Facebook Page" flow.

These need no database (state, pending selection and the Graph calls are
in-process / mocked), so the schema fixture is overridden to a no-op and the
suite runs anywhere.
"""

import uuid
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.http import set_transport
from app.main import app
from app.modules.channels import facebook_oauth as fb


@pytest.fixture(autouse=True)
async def _schema() -> AsyncIterator[None]:
    yield


@pytest.fixture(autouse=True)
def _meta_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "META_APP_ID", "1234567890")
    monkeypatch.setattr(settings.META_APP_SECRET, "get_secret_value", lambda: "app-secret")
    yield
    set_transport(None)


SHOP = uuid.uuid4()
USER = uuid.uuid4()


def test_state_roundtrip_binds_shop_and_user() -> None:
    body = fb.read_state(fb.make_state(SHOP, USER))
    assert body["shop"] == str(SHOP)
    assert body["user"] == str(USER)


def test_state_rejects_tampering_and_garbage() -> None:
    state = fb.make_state(SHOP, USER)
    payload, signature = state.split(".")
    assert fb.read_state(f"{payload}x.{signature}") is None
    assert fb.read_state(f"{payload}.{'A' * len(signature)}") is None
    assert fb.read_state("not-a-state") is None
    assert fb.read_state("") is None


def test_state_expires() -> None:
    state = fb.make_state(SHOP, USER, now=1_000_000)
    assert fb.read_state(state, now=1_000_000 + fb.STATE_TTL_SECONDS - 1) is not None
    assert fb.read_state(state, now=1_000_000 + fb.STATE_TTL_SECONDS + 1) is None


def test_start_url_has_scopes_and_exact_redirect() -> None:
    url = fb.start_url(SHOP, USER)
    parts = urlsplit(url)
    assert parts.netloc == "www.facebook.com"
    assert parts.path == "/v26.0/dialog/oauth"
    query = parse_qs(parts.query)
    assert query["client_id"] == ["1234567890"]
    assert query["scope"] == ["pages_messaging,pages_manage_metadata,pages_show_list"]
    assert query["redirect_uri"] == [fb.redirect_uri()]
    assert fb.read_state(query["state"][0])["shop"] == str(SHOP)


def test_start_url_refuses_when_app_id_missing(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "META_APP_ID", "")
    with pytest.raises(AppError) as exc:
        fb.start_url(SHOP, USER)
    assert exc.value.code == "facebook_not_configured"


def test_pending_pages_hide_tokens_and_bind_to_user() -> None:
    pending_id = fb.store_pending(SHOP, USER, [
        {"id": "111", "name": "China Bazar", "token": "page-token-1"},
        {"id": "222", "name": "Other Page", "token": "page-token-2"},
    ])
    pages = fb.pending_pages(pending_id, SHOP, USER)
    assert pages == [{"id": "111", "name": "China Bazar"},
                     {"id": "222", "name": "Other Page"}]
    assert "page-token" not in str(pages)
    # Another user or shop cannot see or take the selection.
    assert fb.pending_pages(pending_id, SHOP, uuid.uuid4()) is None
    assert fb.take_page(pending_id, uuid.uuid4(), USER, "111") is None
    chosen = fb.take_page(pending_id, SHOP, USER, "222")
    assert chosen["token"] == "page-token-2"
    # Taking pops it: no replay.
    assert fb.pending_pages(pending_id, SHOP, USER) is None


async def test_fetch_pages_exchanges_code_and_lists_pages() -> None:
    seen = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert "app-secret" not in str(request.url)
        assert "page-token" not in str(request.url)
        if request.url.path.endswith("/oauth/access_token"):
            body = parse_qs(request.content.decode())
            if body.get("grant_type") == ["fb_exchange_token"]:
                return httpx.Response(200, json={"access_token": "long-user-token"})
            assert body["client_secret"] == ["app-secret"]
            assert body["code"] == ["the-code"]
            assert body["redirect_uri"] == [fb.redirect_uri()]
            return httpx.Response(200, json={"access_token": "short-user-token"})
        if request.url.path.endswith("/me/accounts"):
            assert request.headers["Authorization"] == "Bearer long-user-token"
            return httpx.Response(200, json={"data": [
                {"id": "111", "name": "China Bazar", "access_token": "page-token-1"},
                {"id": "222", "name": "No Token Page"},
            ]})
        return httpx.Response(404, json={})

    set_transport(httpx.MockTransport(handler))
    pages = await fb.fetch_pages("the-code")
    assert pages == [{"id": "111", "name": "China Bazar", "token": "page-token-1"}]
    assert len(seen) == 3


async def test_fetch_pages_exchange_failure_is_friendly() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "bad code"}})

    set_transport(httpx.MockTransport(handler))
    with pytest.raises(AppError) as exc:
        await fb.fetch_pages("bad-code")
    assert exc.value.code == "facebook_exchange_failed"


async def test_fetch_pages_network_failure_is_friendly() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    set_transport(httpx.MockTransport(handler))
    with pytest.raises(AppError) as exc:
        await fb.fetch_pages("the-code")
    assert exc.value.code == "facebook_unreachable"


async def _get(path: str) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        follow_redirects=False,
    ) as client:
        return await client.get(path)


async def test_callback_cancelled_login_redirects_with_message() -> None:
    res = await _get("/api/channels/facebook/callback?error=access_denied")
    assert res.status_code == 302
    assert res.headers["location"].startswith("/app?fb_error=")


async def test_callback_bad_or_expired_state_redirects_with_message() -> None:
    res = await _get("/api/channels/facebook/callback?code=x&state=forged.state")
    assert res.status_code == 302
    assert "fb_error=" in res.headers["location"]

    expired = fb.make_state(SHOP, USER, now=1_000_000)
    res = await _get(f"/api/channels/facebook/callback?code=x&state={expired}")
    assert res.status_code == 302
    assert "fb_error=" in res.headers["location"]


async def test_start_endpoint_requires_sign_in() -> None:
    res = await _get("/api/channels/facebook/start")
    assert res.status_code == 401
