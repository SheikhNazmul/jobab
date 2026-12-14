"""Password reset + Google sign-in: DB-free unit tests with mocks."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.utils import utcnow
from app.modules.users import google_oauth, mail
from app.modules.users.models import PasswordResetToken
from app.modules.users.service import consume_reset_token, create_reset_token


@pytest.fixture(autouse=True)
def _schema():
    yield


def run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


def test_reset_token_hashed_and_single_use():
    user = SimpleNamespace(id="u1", email="a@b.com", is_active=True)
    session = MagicMock()
    session.execute = AsyncMock()
    session.flush = AsyncMock()
    added = []
    session.add = added.append
    token = run(create_reset_token(session, user))
    row = added[0]
    assert isinstance(row, PasswordResetToken)
    assert row.token_hash != token and len(row.token_hash) == 64
    assert row.expires_at - utcnow() <= timedelta(hours=1)

    # consume: valid once, then used
    session2 = MagicMock()
    session2.scalar = AsyncMock(return_value=row)
    session2.get = AsyncMock(return_value=user)
    session2.execute = AsyncMock()
    assert run(consume_reset_token(session2, token)) is user
    assert row.used_at is not None
    assert run(consume_reset_token(session2, token)) is None


def test_reset_token_expired():
    row = PasswordResetToken(token_hash="x" * 64, user_id="u1",
                             expires_at=utcnow() - timedelta(minutes=1))
    session = MagicMock()
    session.scalar = AsyncMock(return_value=row)
    assert run(consume_reset_token(session, "whatever")) is None


def test_mail_without_smtp_logs_link_only(caplog):
    with patch.object(mail.settings, "SMTP_HOST", ""):
        assert run(mail.send_reset_email("a@b.com", "tok123")) is False
    assert "reset_token=tok123" in caplog.text


def test_google_state_roundtrip_and_forgery():
    state = google_oauth.make_state()
    assert google_oauth.read_state(state)
    assert not google_oauth.read_state(state[:-2] + "xx")
    assert not google_oauth.read_state("garbage")
    old = google_oauth.make_state(now=0)
    assert not google_oauth.read_state(old)


def test_google_start_url_and_redirect():
    assert google_oauth.redirect_uri().endswith("/api/auth/google/callback")
    with patch.object(google_oauth.settings, "GOOGLE_CLIENT_ID", "cid"), \
         patch.object(google_oauth.settings, "GOOGLE_CLIENT_SECRET",
                      SimpleNamespace(get_secret_value=lambda: "sec")):
        url = google_oauth.start_url()
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "client_id=cid" in url and "scope=openid+email+profile" in url


def test_google_fetch_profile_mocked():
    token_res = SimpleNamespace(status_code=200,
                                json=lambda: {"access_token": "at"})
    info_res = SimpleNamespace(status_code=200, json=lambda: {
        "email": "Owner@Gmail.com", "name": "Owner",
        "email_verified": True, "sub": "123"})
    client = MagicMock()
    client.post = AsyncMock(return_value=token_res)
    client.get = AsyncMock(return_value=info_res)
    with patch.object(google_oauth, "http_client", return_value=client):
        profile = run(google_oauth.fetch_profile("code"))
    assert profile["email"] == "owner@gmail.com"
    assert profile["email_verified"] is True
    # secret goes in POST body, never URL
    assert "client_secret" in client.post.call_args.kwargs["data"]


def test_routes_registered():
    from app.modules.users.router import router
    paths = {(r.path, m) for r in router.routes for m in getattr(r, "methods", set())}
    assert ("/api/auth/forgot-password", "POST") in paths
    assert ("/api/auth/reset-password", "POST") in paths
    assert ("/api/auth/password", "POST") in paths
    assert ("/api/auth/google/start", "GET") in paths
    assert ("/api/auth/google/callback", "GET") in paths
    assert ("/api/auth/google/config", "GET") in paths
