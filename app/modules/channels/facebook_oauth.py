"""Facebook Login: "Connect Facebook Page" without pasting a token.

Flow: the dashboard asks for a start URL, the shop owner approves on
facebook.com, Meta redirects back to our callback with a code, we exchange
it server-side, list the Pages they manage, and hold those Page tokens
server-side (encrypted, minutes only) until they pick one in the dashboard.
Page tokens never reach the browser.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.http import http_client
from app.core.security import decrypt_secret, encrypt_secret

log = logging.getLogger("app.channels.facebook_oauth")
settings = get_settings()

# Messenger + the Page's linked Instagram account (DMs). Advanced access
# for other businesses needs Meta App Review.
# Comment permissions (pages_read_user_content, pages_manage_engagement,
# instagram_manage_comments) are deliberately NOT requested here: they are
# not added to the Meta app's use cases, so Facebook rejects the whole
# dialog with "Invalid Scopes: ..." before Page selection. Comment
# auto-reply code stays in place; add those permissions to the Meta app
# first, then re-add them here.
SCOPES = (
    "pages_messaging,pages_manage_metadata,pages_show_list,"
    "pages_read_engagement,"
    "instagram_basic,instagram_manage_messages"
)
STATE_TTL_SECONDS = 10 * 60
PENDING_TTL_SECONDS = 10 * 60
CALLBACK_PATH = "/api/channels/facebook/callback"


def redirect_uri() -> str:
    return f"{settings.base_url}{CALLBACK_PATH}"


def configured() -> bool:
    return bool(settings.META_APP_ID and settings.META_APP_SECRET.get_secret_value())


# --- signed state -------------------------------------------------------------
# Binds the OAuth round-trip to the shop + user who started it, so a callback
# cannot be replayed into another shop (CSRF / session swapping).


def _sign(payload: bytes) -> str:
    key = settings.SECRET_KEY.get_secret_value().encode()
    mac = hmac.new(key, b"jobab/facebook-oauth-state/v1:" + payload, hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()).decode().rstrip("=")


def make_state(shop_id: uuid.UUID, user_id: uuid.UUID, *, now: float | None = None) -> str:
    body = {
        "shop": str(shop_id),
        "user": str(user_id),
        "exp": int((now if now is not None else time.time()) + STATE_TTL_SECONDS),
        "nonce": secrets.token_urlsafe(16),
    }
    payload = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload.encode())}"


def read_state(state: str, *, now: float | None = None) -> dict[str, Any] | None:
    """Returns the state body, or None for anything forged/expired/malformed."""
    try:
        payload, signature = state.split(".", 1)
    except (ValueError, AttributeError):
        return None
    if not hmac.compare_digest(signature, _sign(payload.encode())):
        return None
    try:
        padded = payload + "=" * (-len(payload) % 4)
        body = json.loads(base64.urlsafe_b64decode(padded.encode()))
        uuid.UUID(body["shop"])
        uuid.UUID(body["user"])
        if int(body["exp"]) < (now if now is not None else time.time()):
            return None
    except (ValueError, KeyError, TypeError):
        return None
    return body


def start_url(shop_id: uuid.UUID, user_id: uuid.UUID) -> str:
    if not configured():
        raise AppError(
            "Facebook connect is not set up on this server yet (META_APP_ID missing).",
            code="facebook_not_configured", status_code=503,
        )
    params = {
        "client_id": settings.META_APP_ID,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "state": make_state(shop_id, user_id),
    }
    if settings.META_LOGIN_CONFIG_ID:
        # Facebook Login for Business: permissions/assets come from the
        # saved configuration; a raw scope list is ignored/mis-granted.
        params["config_id"] = settings.META_LOGIN_CONFIG_ID
        params["override_default_response_type"] = "true"
    else:
        params["scope"] = SCOPES
    version = settings.META_GRAPH_VERSION
    return f"https://www.facebook.com/{version}/dialog/oauth?{urlencode(params)}"


# --- Graph calls (tokens in headers / POST bodies, never URLs or logs) --------


def _graph(path: str) -> str:
    return f"{settings.META_GRAPH_BASE}/{settings.META_GRAPH_VERSION}/{path}"


async def _exchange_code(code: str) -> str:
    """Authorization code -> short-lived user token. Secret stays server-side."""
    response = await http_client().post(
        _graph("oauth/access_token"),
        data={
            "client_id": settings.META_APP_ID,
            "client_secret": settings.META_APP_SECRET.get_secret_value(),
            "redirect_uri": redirect_uri(),
            "code": code,
        },
        timeout=20,
    )
    if response.status_code >= 300:
        log.warning("Facebook code exchange rejected: HTTP %s", response.status_code)
        raise AppError("Facebook did not accept the login. Try again.",
                       code="facebook_exchange_failed", status_code=502)
    token = str(response.json().get("access_token", ""))
    if not token:
        raise AppError("Facebook did not return a token. Try again.",
                       code="facebook_exchange_failed", status_code=502)
    return token


async def _long_lived(user_token: str) -> str:
    """Best-effort: a long-lived user token makes the Page tokens durable.
    Falls back to the short-lived token rather than failing the connect."""
    try:
        response = await http_client().post(
            _graph("oauth/access_token"),
            data={
                "grant_type": "fb_exchange_token",
                "client_id": settings.META_APP_ID,
                "client_secret": settings.META_APP_SECRET.get_secret_value(),
                "fb_exchange_token": user_token,
            },
            timeout=20,
        )
        if response.status_code < 300:
            token = str(response.json().get("access_token", ""))
            if token:
                return token
    except httpx.HTTPError:
        pass
    return user_token


def _page_rows(items: Any) -> list[dict[str, str]]:
    pages = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        page_id = str(item.get("id", ""))
        token = str(item.get("access_token", ""))
        if page_id and token:
            pages.append({"id": page_id,
                          "name": str(item.get("name", "") or page_id),
                          "token": token})
    return pages


def _error_code(response: httpx.Response) -> str:
    try:
        return str((response.json().get("error") or {}).get("code", ""))
    except (ValueError, AttributeError):
        return ""


async def _me_accounts(user_token: str) -> list[dict[str, str]]:
    response = await http_client().get(
        _graph("me/accounts"),
        params={"fields": "id,name,access_token", "limit": 100},
        headers={"Authorization": f"Bearer {user_token}"},
        timeout=20,
    )
    if response.status_code >= 300:
        log.warning("Facebook /me/accounts rejected: HTTP %s code %s",
                    response.status_code, _error_code(response))
        return []
    return _page_rows(response.json().get("data"))


# Page permissions whose granular target_ids are Page IDs (Instagram scopes
# carry Instagram account IDs instead, so they are not listed here).
_PAGE_SCOPES = ("pages_show_list", "pages_messaging", "pages_manage_metadata",
                "pages_read_engagement")


async def _granular_page_ids(user_token: str) -> list[str]:
    """Page IDs the owner explicitly selected in the Login-for-Business
    dialog. Granular-scope tokens return an empty /me/accounts, so the
    selection only shows up in debug_token's granular_scopes. Tokens and
    the app secret travel only to graph.facebook.com, never logs."""
    app_token = f"{settings.META_APP_ID}|{settings.META_APP_SECRET.get_secret_value()}"
    try:
        # debug_token is a GET endpoint in the Graph API; POST is rejected.
        response = await http_client().get(
            _graph("debug_token"),
            params={"input_token": user_token, "access_token": app_token},
            timeout=20,
        )
    except httpx.HTTPError as exc:
        log.warning("Facebook debug_token network failure: %s", type(exc).__name__)
        return []
    if response.status_code >= 300:
        log.warning("Facebook debug_token rejected: HTTP %s code %s",
                    response.status_code, _error_code(response))
        return []
    data = response.json().get("data") or {}
    ids: list[str] = []
    for entry in data.get("granular_scopes") or []:
        if not isinstance(entry, dict) or entry.get("scope") not in _PAGE_SCOPES:
            continue
        for target in entry.get("target_ids") or []:
            target_id = str(target)
            if target_id and target_id not in ids:
                ids.append(target_id)
    log.info("Facebook granular Page selection: %d Page(s)", len(ids))
    return ids


async def _fetch_page(page_id: str, user_token: str) -> dict[str, str] | None:
    try:
        response = await http_client().get(
            _graph(page_id),
            params={"fields": "id,name,access_token"},
            headers={"Authorization": f"Bearer {user_token}"},
            timeout=20,
        )
    except httpx.HTTPError as exc:
        log.warning("Facebook Page fetch network failure: %s", type(exc).__name__)
        return None
    if response.status_code >= 300:
        log.warning("Facebook Page fetch rejected: HTTP %s code %s",
                    response.status_code, _error_code(response))
        return None
    rows = _page_rows([response.json()])
    return rows[0] if rows else None


async def _business_pages(user_token: str) -> list[dict[str, str]]:
    """Pages owned by / shared with the user's business portfolios — the
    other place Login-for-Business Pages surface when /me/accounts is empty."""
    try:
        response = await http_client().get(
            _graph("me/businesses"),
            params={
                "fields": ("owned_pages{id,name,access_token},"
                           "client_pages{id,name,access_token}"),
                "limit": 100,
            },
            headers={"Authorization": f"Bearer {user_token}"},
            timeout=20,
        )
    except httpx.HTTPError as exc:
        log.warning("Facebook /me/businesses network failure: %s",
                    type(exc).__name__)
        return []
    if response.status_code >= 300:
        log.warning("Facebook /me/businesses rejected: HTTP %s code %s",
                    response.status_code, _error_code(response))
        return []
    pages: list[dict[str, str]] = []
    seen: set[str] = set()
    for business in response.json().get("data") or []:
        if not isinstance(business, dict):
            continue
        for key in ("owned_pages", "client_pages"):
            for row in _page_rows((business.get(key) or {}).get("data")):
                if row["id"] not in seen:
                    seen.add(row["id"])
                    pages.append(row)
    return pages


async def fetch_pages(code: str) -> list[dict[str, str]]:
    """Pages the approving user manages: id, name, Page access token.

    Classic Facebook Login lists them at /me/accounts. Facebook Login for
    Business instead grants granular scopes for the exact assets picked in
    the dialog and /me/accounts comes back empty, so fall back to the
    debug_token selection, then to business-portfolio Pages. The
    long-lived token is tried first (durable Page tokens); the original
    short-lived token is retried for discovery in case the exchange
    dropped the granular selection.
    """
    try:
        short_token = await _exchange_code(code)
        long_token = await _long_lived(short_token)
        tokens = [long_token] + ([short_token] if short_token != long_token else [])

        for token in tokens:
            pages = await _me_accounts(token)
            if pages:
                log.info("Facebook Pages via /me/accounts: %d", len(pages))
                return pages

        page_ids: list[str] = []
        for token in tokens:
            page_ids = await _granular_page_ids(token)
            if page_ids:
                break
        if page_ids:
            pages = []
            for page_id in page_ids:
                row = None
                for token in tokens:
                    row = await _fetch_page(page_id, token)
                    if row:
                        break
                if row:
                    pages.append(row)
            if pages:
                log.info("Facebook Pages via granular selection: %d", len(pages))
                return pages

        for token in tokens:
            pages = await _business_pages(token)
            if pages:
                log.info("Facebook Pages via business portfolios: %d", len(pages))
                return pages
    except httpx.HTTPError as exc:
        log.warning("Facebook connect network failure: %s", type(exc).__name__)
        raise AppError("Could not reach Facebook. Try again.",
                       code="facebook_unreachable", status_code=502) from exc
    log.warning("Facebook connect found no Pages on any discovery route")
    return []


async def fetch_linked_instagram(page_id: str, page_token: str) -> dict[str, str] | None:
    """The Instagram professional account linked to a Page, if any.

    Best-effort: no linked account, missing permission or a network failure
    returns None so connecting the Page itself never fails over Instagram.
    The Page token travels in the header, never the URL or logs.
    """
    try:
        response = await http_client().get(
            _graph(page_id),
            params={"fields": "instagram_business_account{id,username,name}"},
            headers={"Authorization": f"Bearer {page_token}"},
            timeout=20,
        )
    except httpx.HTTPError as exc:
        log.warning("Linked Instagram lookup failed: %s", type(exc).__name__)
        return None
    if response.status_code >= 300:
        log.warning("Linked Instagram lookup rejected: HTTP %s", response.status_code)
        return None
    try:
        account = response.json().get("instagram_business_account") or {}
    except (ValueError, AttributeError):
        return None
    ig_id = str(account.get("id", ""))
    if not ig_id:
        return None
    username = str(account.get("username", "") or "").strip().lstrip("@")
    name = str(account.get("name", "") or "").strip()
    return {"id": ig_id, "username": username,
            "name": name or (f"@{username}" if username else ig_id)}


# --- pending selection ---------------------------------------------------------
# In-memory on purpose: the picker is used seconds after the callback, and a
# restart simply asks the owner to connect again. Tokens are encrypted at
# rest in the dict and bound to the shop + user who approved.

_pending: dict[str, dict[str, Any]] = {}


def _sweep(now: float) -> None:
    for key in [k for k, v in _pending.items() if v["exp"] < now]:
        del _pending[key]


def store_pending(shop_id: uuid.UUID, user_id: uuid.UUID,
                  pages: list[dict[str, str]]) -> str:
    now = time.time()
    _sweep(now)
    # One pending selection per shop+user; a new attempt replaces the old.
    for key in [k for k, v in _pending.items()
                if v["shop"] == str(shop_id) and v["user"] == str(user_id)]:
        del _pending[key]
    pending_id = secrets.token_urlsafe(24)
    _pending[pending_id] = {
        "shop": str(shop_id),
        "user": str(user_id),
        "exp": now + PENDING_TTL_SECONDS,
        "pages_encrypted": encrypt_secret(json.dumps(pages)),
    }
    return pending_id


def _load(pending_id: str, shop_id: uuid.UUID,
          user_id: uuid.UUID) -> list[dict[str, str]] | None:
    _sweep(time.time())
    row = _pending.get(pending_id)
    if row is None or row["shop"] != str(shop_id) or row["user"] != str(user_id):
        return None
    try:
        return json.loads(decrypt_secret(row["pages_encrypted"]))
    except (ValueError, AppError):
        return None


def pending_pages(pending_id: str, shop_id: uuid.UUID,
                  user_id: uuid.UUID) -> list[dict[str, str]] | None:
    """Id + name only; tokens stay on the server."""
    pages = _load(pending_id, shop_id, user_id)
    if pages is None:
        return None
    return [{"id": p["id"], "name": p["name"]} for p in pages]


def take_page(pending_id: str, shop_id: uuid.UUID, user_id: uuid.UUID,
              page_id: str) -> dict[str, str] | None:
    """Pops the whole pending selection and returns the chosen Page."""
    pages = _load(pending_id, shop_id, user_id)
    if pages is None:
        return None
    chosen = next((p for p in pages if p["id"] == page_id), None)
    if chosen is not None:
        _pending.pop(pending_id, None)
    return chosen
