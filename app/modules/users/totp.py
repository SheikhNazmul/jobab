"""TOTP two-factor authentication (RFC 6238), standard library only.

The shared secret is stored encrypted at rest (same Fernet key as channel
tokens). Recovery codes are stored only as SHA-256 hashes and each works
once. A code is accepted for the current 30-second step plus one step of
clock drift either side, and the last accepted counter is remembered so a
code cannot be replayed inside its window.
"""

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote

from app.core.security import decrypt_secret, encrypt_secret, token_hash
from app.modules.users.models import User

STEP_SECONDS = 30
DIGITS = 6
RECOVERY_CODE_COUNT = 8


def new_secret() -> str:
    """160-bit base32 secret, the size authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def otpauth_url(secret: str, email: str, issuer: str = "Jobab") -> str:
    label = quote(f"{issuer}:{email}", safe="")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer, safe='')}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )


def _code_at(secret: str, counter: int) -> str:
    padded = secret.upper() + "=" * (-len(secret) % 8)
    key = base64.b32decode(padded)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()  # noqa: S324
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10**DIGITS)).zfill(DIGITS)


def code_for(secret: str, at: float | None = None) -> str:
    """Current code for a secret. Used by tests; never exposed by the API."""
    return _code_at(secret, int((time.time() if at is None else at) // STEP_SECONDS))


def verify_code(secret: str, code: str, last_counter: int = -1,
                at: float | None = None) -> int | None:
    """Return the matched counter, or None. Counters at or before
    ``last_counter`` are refused, so a code works exactly once."""
    cleaned = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(cleaned) != DIGITS or not secret:
        return None
    now_counter = int((time.time() if at is None else at) // STEP_SECONDS)
    for counter in (now_counter, now_counter - 1, now_counter + 1):
        if counter <= last_counter:
            continue
        if hmac.compare_digest(_code_at(secret, counter), cleaned):
            return counter
    return None


def _normalize_recovery(code: str) -> str:
    return "".join(ch for ch in (code or "") if ch.isalnum()).upper()


def new_recovery_codes() -> list[str]:
    return [
        f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
        for _ in range(RECOVERY_CODE_COUNT)
    ]


def hash_recovery_codes(codes: list[str]) -> str:
    return json.dumps([token_hash(_normalize_recovery(c)) for c in codes])


def consume_recovery_code(user: User, code: str) -> bool:
    """True (and the code is spent) when ``code`` matches a stored hash."""
    try:
        hashes = json.loads(user.totp_recovery_hashes or "[]")
    except ValueError:
        hashes = []
    digest = token_hash(_normalize_recovery(code))
    for stored in hashes:
        if hmac.compare_digest(stored, digest):
            hashes.remove(stored)
            user.totp_recovery_hashes = json.dumps(hashes)
            return True
    return False


def check_user_code(user: User, code: str) -> bool:
    """Accept a TOTP code or a one-time recovery code for an enabled user."""
    if not user.totp_enabled:
        return False
    secret = decrypt_secret(user.totp_secret_encrypted)
    counter = verify_code(secret, code, user.totp_last_counter)
    if counter is not None:
        user.totp_last_counter = counter
        return True
    return consume_recovery_code(user, code)


def begin_setup(user: User) -> tuple[str, str]:
    """Create a pending secret; it only becomes active after confirmation."""
    secret = new_secret()
    user.totp_pending_encrypted = encrypt_secret(secret)
    return secret, otpauth_url(secret, user.email)


def confirm_setup(user: User, code: str) -> list[str] | None:
    """Activate the pending secret when the code matches; returns the
    one-time recovery codes to show the user exactly once."""
    if not user.totp_pending_encrypted:
        return None
    secret = decrypt_secret(user.totp_pending_encrypted)
    counter = verify_code(secret, code)
    if counter is None:
        return None
    codes = new_recovery_codes()
    user.totp_secret_encrypted = user.totp_pending_encrypted
    user.totp_pending_encrypted = ""
    user.totp_enabled = True
    user.totp_last_counter = counter
    user.totp_recovery_hashes = hash_recovery_codes(codes)
    return codes


def disable(user: User) -> None:
    user.totp_enabled = False
    user.totp_secret_encrypted = ""
    user.totp_pending_encrypted = ""
    user.totp_recovery_hashes = "[]"
    user.totp_last_counter = -1
