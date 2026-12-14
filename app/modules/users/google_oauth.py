"""Continue with Google (OIDC authorization-code flow).

The dashboard button links to /api/auth/google/start; Google redirects back
to /api/auth/google/callback with a code; we exchange it server-side and read
the verified email from Google's userinfo endpoint. The client secret never
leaves the server.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.http import http_client

log = logging.getLogger("app.users.google_oauth")
settings = get_settings()

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - a URL, not a secret
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
CALLBACK_PATH = "/api/auth/google/callback"
STATE_TTL_SECONDS = 10 * 60


def redirect_uri() -> str:
    return f"{settings.base_url}{CALLBACK_PATH}"


def configured() -> bool:
    return settings.google_configured


def _sign(payload: bytes) -> str:
    key = settings.SECRET_KEY.get_secret_value().encode()
    mac = hmac.new(key, b"jobab/google-oauth-state/v1:" + payload, hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()).decode().rstrip("=")


def make_state(*, now: float | None = None) -> str:
    body = {
        "exp": int((now if now is not None else time.time()) + STATE_TTL_SECONDS),
        "nonce": secrets.token_urlsafe(16),
    }
    payload = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload.encode())}"


def read_state(state: str, *, now: float | None = None) -> bool:
    try:
        payload, signature = state.split(".", 1)
    except (ValueError, AttributeError):
        return False
    if not hmac.compare_digest(signature, _sign(payload.encode())):
        return False
    try:
        padded = payload + "=" * (-len(payload) % 4)
        body = json.loads(base64.urlsafe_b64decode(padded.encode()))
        return int(body["exp"]) >= (now if now is not None else time.time())
    except (ValueError, KeyError, TypeError):
        return False


def start_url() -> str:
    if not configured():
        raise AppError("Google sign-in is not set up on this server yet.",
                       code="google_not_configured", status_code=503)
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": make_state(),
        "prompt": "select_account",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def fetch_profile(code: str) -> dict[str, Any]:
    """Code -> {email, name, email_verified} from Google."""
    try:
        token_res = await http_client().post(
            TOKEN_URL,
            data={
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET.get_secret_value(),
                "redirect_uri": redirect_uri(),
                "grant_type": "authorization_code",
                "code": code,
            },
            timeout=20,
        )
        if token_res.status_code >= 300:
            log.warning("Google code exchange rejected: HTTP %s", token_res.status_code)
            raise AppError("Google did not accept the sign-in. Try again.",
                           code="google_exchange_failed", status_code=502)
        access_token = str(token_res.json().get("access_token", ""))
        if not access_token:
            raise AppError("Google did not return a token. Try again.",
                           code="google_exchange_failed", status_code=502)
        info_res = await http_client().get(
            USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=20,
        )
    except httpx.HTTPError as exc:
        log.warning("Google sign-in network failure: %s", type(exc).__name__)
        raise AppError("Could not reach Google. Try again.",
                       code="google_unreachable", status_code=502) from exc
    if info_res.status_code >= 300:
        raise AppError("Google would not share the profile. Try again.",
                       code="google_profile_failed", status_code=502)
    data = info_res.json()
    return {
        "email": str(data.get("email", "")).strip().lower(),
        "name": str(data.get("name", "")).strip(),
        "email_verified": data.get("email_verified") is True,
        "sub": str(data.get("sub", "")),
    }
