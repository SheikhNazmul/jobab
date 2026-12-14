"""Security hardening: lockout, TOTP 2FA, headers, session idle expiry.

DB-free unit tests (the VM has no Postgres); route wiring is checked via
the OpenAPI table.
"""

import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.core.middleware import _security_headers
from app.core.utils import utcnow
from app.modules.users import totp
from app.modules.users.models import User
from app.modules.users.service import (
    clear_login_failures,
    is_locked,
    record_login_failure,
)


@pytest.fixture(autouse=True)
def _schema():
    yield


def make_user(**kw) -> User:
    user = User(email="owner@test.shop", name="Owner", password="x")
    user.failed_login_count = 0
    user.locked_until = None
    user.totp_enabled = False
    user.totp_secret_encrypted = ""
    user.totp_pending_encrypted = ""
    user.totp_recovery_hashes = "[]"
    user.totp_last_counter = -1
    for key, value in kw.items():
        setattr(user, key, value)
    return user


# --- lockout -------------------------------------------------------------------


def test_lockout_after_max_failures_and_clear():
    user = make_user()
    for _ in range(4):
        assert record_login_failure(user) is False
        assert not is_locked(user)
    assert record_login_failure(user) is True
    assert is_locked(user)
    assert user.locked_until > utcnow() + timedelta(minutes=10)
    clear_login_failures(user)
    assert user.failed_login_count == 0 and not is_locked(user)


def test_lockout_escalates_but_caps():
    user = make_user(failed_login_count=30)
    record_login_failure(user)
    assert user.locked_until <= utcnow() + timedelta(hours=4, minutes=1)


# --- TOTP ----------------------------------------------------------------------


def test_totp_rfc6238_vector():
    # RFC 6238 SHA-1 test secret "12345678901234567890" in base32.
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp.code_for(secret, at=59) == "287082"
    assert totp.verify_code(secret, "287082", at=59) == 1
    assert totp.verify_code(secret, "000000", at=59) is None


def test_totp_replay_refused():
    secret = totp.new_secret()
    now = time.time()
    code = totp.code_for(secret, at=now)
    counter = totp.verify_code(secret, code, at=now)
    assert counter is not None
    assert totp.verify_code(secret, code, last_counter=counter, at=now) is None


def test_setup_confirm_recovery_and_disable():
    user = make_user()
    secret, url = totp.begin_setup(user)
    assert url.startswith("otpauth://totp/") and secret in url
    assert not user.totp_enabled
    assert totp.confirm_setup(user, "000000") is None
    codes = totp.confirm_setup(user, totp.code_for(secret))
    assert codes and len(codes) == totp.RECOVERY_CODE_COUNT
    assert user.totp_enabled and secret not in user.totp_secret_encrypted
    # Recovery code works once, case/dash-insensitively.
    assert totp.check_user_code(user, codes[0].lower().replace("-", ""))
    assert not totp.check_user_code(user, codes[0])
    totp.disable(user)
    assert not user.totp_enabled and not totp.check_user_code(user, codes[1])


# --- headers -------------------------------------------------------------------


def test_security_headers():
    headers = _security_headers("/app")
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert headers["Cache-Control"] == "no-store"
    widget = _security_headers("/widget.js")
    assert widget["Cross-Origin-Resource-Policy"] == "cross-origin"
    frame = _security_headers("/widget/frame")
    assert "frame-ancestors *" in frame["Content-Security-Policy"]


# --- wiring --------------------------------------------------------------------


def test_two_factor_routes_registered():
    from app.main import app

    paths = set(app.openapi()["paths"])
    assert {"/api/auth/2fa/verify", "/api/auth/2fa/setup",
            "/api/auth/2fa/confirm", "/api/auth/2fa/disable"} <= paths


def test_session_idle_setting():
    from app.core.config import get_settings

    settings = get_settings()
    assert 0 < settings.SESSION_IDLE_HOURS <= settings.SESSION_DAYS * 24
    assert settings.LOGIN_MAX_FAILURES >= 3


def test_idle_session_rejected():
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from app.core.errors import Unauthorized
    from app.core.security import token_hash
    from app.modules.users.deps import load_auth

    now = utcnow()
    user_session = SimpleNamespace(
        expires_at=now + timedelta(days=1),
        last_seen_at=now - timedelta(days=30),  # idle far past the limit
    )
    user = SimpleNamespace(is_active=True)
    shop = SimpleNamespace(is_active=True)
    membership = SimpleNamespace(role="owner")
    session = MagicMock()
    session.execute = AsyncMock(
        return_value=SimpleNamespace(
            first=lambda: (user_session, user, shop, membership)))
    session.commit = AsyncMock()
    request = SimpleNamespace(cookies={"sid": "tok", "__Host-sid": "tok"})
    assert token_hash("tok")
    with pytest.raises(Unauthorized):
        asyncio.run(load_auth(session, request))
