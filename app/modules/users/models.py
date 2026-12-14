import enum
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimeStampMixin, value_enum


class ApprovalStatus(enum.StrEnum):
    PENDING = "pending"   # signed up, waiting for the platform owner
    APPROVED = "approved"  # may use the dashboard and AI
    REJECTED = "rejected"  # blocked by the platform owner


class User(Base, TimeStampMixin):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # Argon2id hash, never the password itself.
    password: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # Owner approval: new signups start pending. Existing rows default to
    # approved in the migration, so nobody already using Jobab is locked out.
    approval_status: Mapped[ApprovalStatus] = mapped_column(
        value_enum(ApprovalStatus), default=ApprovalStatus.APPROVED, index=True,
        server_default=ApprovalStatus.APPROVED.value)
    approval_decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    approval_decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Login lockout: consecutive failures and when the lock lifts. Persisted
    # so restarting the process does not reset an attacker's budget.
    failed_login_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    # TOTP 2FA. Secrets are Fernet-encrypted; recovery codes are SHA-256
    # hashes (JSON list) and each works once.
    totp_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false")
    totp_secret_encrypted: Mapped[str] = mapped_column(
        String(255), default="", server_default="")
    totp_pending_encrypted: Mapped[str] = mapped_column(
        String(255), default="", server_default="")
    totp_recovery_hashes: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]")
    totp_last_counter: Mapped[int] = mapped_column(
        BigInteger, default=-1, server_default="-1")


class UserSession(Base):
    """A signed-in browser. Only the SHA-256 of the cookie value is stored."""

    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"))
    ip: Mapped[str] = mapped_column(String(64), default="", server_default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

class PasswordResetToken(Base):
    """One forgot-password link. Only the SHA-256 of the token is stored."""

    __tablename__ = "password_reset_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TwoFactorChallenge(Base):
    """Password (or Google) accepted, TOTP code still owed. The browser
    holds the raw token in a short-lived HttpOnly cookie; only its hash
    is stored, like sessions and reset tokens."""

    __tablename__ = "two_factor_challenges"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    shop_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shops.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
