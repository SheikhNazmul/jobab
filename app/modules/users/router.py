from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import update

from app.core.config import get_settings
from app.core.errors import AppError, Conflict, Forbidden, Unauthorized
from app.core.ratelimit import enforce
from app.core.security import hash_password, new_token, validate_new_password, verify_password
from app.core.utils import clean_text, client_ip
from app.db.session import SessionDep, SessionLocal
from app.modules.shops.models import Role
from app.modules.shops.service import audit, create_shop, credits_left
from app.modules.users import google_oauth, totp
from app.modules.users.deps import AuthAnyDep, AuthContext, AuthDep
from app.modules.users.mail import send_reset_email
from app.modules.users.models import ApprovalStatus, User
from app.modules.users.schemas import (
    ChangePasswordIn,
    ForgotPasswordIn,
    LoginIn,
    ResetPasswordIn,
    SignupIn,
    TwoFactorCodeIn,
    TwoFactorDisableIn,
    TwoFactorSetupIn,
)
from app.modules.users.service import (
    authenticate,
    clear_login_failures,
    consume_reset_token,
    create_reset_token,
    create_user,
    end_other_sessions,
    end_session,
    end_two_factor_challenge,
    first_membership,
    get_user_by_email,
    initial_approval,
    is_approved,
    is_locked,
    load_two_factor_challenge,
    normalize_email,
    record_login_failure,
    start_session,
    start_two_factor_challenge,
)

settings = get_settings()
router = APIRouter(prefix="/api/auth", tags=["auth"])


def me_payload(auth: AuthContext) -> dict:
    shop = auth.shop
    return {
        "user": {"id": auth.user.id, "name": auth.user.name, "email": auth.user.email},
        "shop": {
            "id": shop.id,
            "name": shop.name,
            "plan": shop.plan,
            "credits_total": shop.credits_total,
            "credits_used": shop.credits_used,
            "credits_left": credits_left(shop),
            "period_ends_at": shop.period_ends_at,
        },
        "role": auth.role.value,
        "two_factor_enabled": auth.user.totp_enabled,
        "approval_status": ("approved" if auth.is_admin
                            else auth.user.approval_status.value),
        "is_admin": auth.is_admin,
        "app": {
            "name": settings.APP_NAME,
            "base_url": settings.base_url,
            "ai_ready": settings.AI_ENABLED and settings.llm_configured,
            "vision": settings.LLM_VISION,
            "voice": settings.stt_configured,
            "meta_ready": settings.meta_configured,
            "semantic_search": bool(settings.EMBEDDING_MODEL),
        },
    }


async def _audit_failure(action: str, email: str, ip: str) -> None:
    # A failed request rolls its transaction back, so this note is written
    # in a transaction of its own.
    async with SessionLocal() as session:
        await audit(session, action, detail={"email": email}, ip=ip)
        await session.commit()


@router.post("/signup", status_code=201)
async def signup(body: SignupIn, request: Request, response: Response, session: SessionDep):
    ip = client_ip(request)
    enforce(f"signup:{ip}", 5, 3600)
    if not settings.ALLOW_SIGNUP:
        raise Forbidden("Sign-up is closed. Ask the team for an account.")
    validate_new_password(body.password, body.email)
    if await get_user_by_email(session, body.email):
        raise Conflict("An account with this email already exists. Sign in instead.")

    user = await create_user(session, body.name, body.email, body.password,
                             approval_status=initial_approval(body.email))
    shop = await create_shop(session, clean_text(body.shop_name, 160), user)
    await audit(session, "auth.signup", shop_id=shop.id, user_id=user.id, ip=ip,
                detail={"approval_status": user.approval_status.value})
    await start_session(session, user, shop.id, request, response)
    return me_payload(AuthContext(user=user, shop=shop, role=Role.OWNER, session_hash=""))


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response, session: SessionDep):
    ip = client_ip(request)
    email = normalize_email(body.email)
    enforce(f"login-ip:{ip}", 20, 300)
    enforce(
        f"login-email:{email}",
        6,
        300,
        "Too many sign-in attempts for this account. Wait five minutes and try again.",
    )
    existing = await get_user_by_email(session, email)
    if existing is not None and is_locked(existing):
        await _audit_failure("auth.login_locked", email, ip)
        # Same message as a wrong password: lock state must not reveal
        # that the account exists.
        raise Unauthorized("Email or password is incorrect.")
    user = await authenticate(session, email, body.password)
    membership = await first_membership(session, user.id) if user else None
    if user is None or membership is None:
        if existing is not None and existing.is_active:
            locked = record_login_failure(existing)
            await session.commit()
            if locked:
                await _audit_failure("auth.account_locked", email, ip)
        await _audit_failure("auth.login_failed", email, ip)
        # One message for every failure, so nobody can test which emails exist.
        raise Unauthorized("Email or password is incorrect.")

    if user.approval_status == ApprovalStatus.REJECTED and not is_approved(user):
        await _audit_failure("auth.login_rejected", email, ip)
        raise Forbidden("Your account was not approved. Contact the Jobab team.",
                        code="approval_rejected")
    clear_login_failures(user)
    if user.totp_enabled:
        await start_two_factor_challenge(session, user, membership.shop_id, response)
        await audit(session, "auth.two_factor_challenged",
                    shop_id=membership.shop_id, user_id=user.id, ip=ip)
        return {"ok": False, "two_factor_required": True}
    await audit(
        session, "auth.login", shop_id=membership.shop_id, user_id=user.id, ip=ip
    )
    await start_session(session, user, membership.shop_id, request, response)
    return {"ok": True}


@router.post("/2fa/verify")
async def two_factor_verify(body: TwoFactorCodeIn, request: Request,
                            response: Response, session: SessionDep):
    """Second step of sign-in: TOTP or one-time recovery code."""
    ip = client_ip(request)
    enforce(f"2fa-ip:{ip}", 20, 300)
    challenge = await load_two_factor_challenge(session, request)
    if challenge is None:
        raise Unauthorized("Sign in again to continue.")
    enforce(f"2fa-user:{challenge.user_id}", 6, 300,
            "Too many codes. Wait five minutes and sign in again.")
    user = await session.get(User, challenge.user_id)
    if user is None or not user.is_active or not totp.check_user_code(user, body.code):
        await _audit_failure("auth.two_factor_failed",
                             user.email if user else "", ip)
        raise Unauthorized("That code is incorrect.")
    if user.approval_status == ApprovalStatus.REJECTED and not is_approved(user):
        raise Forbidden("Your account was not approved. Contact the Jobab team.",
                        code="approval_rejected")
    shop_id = challenge.shop_id
    await end_two_factor_challenge(session, request, response)
    await audit(session, "auth.login", shop_id=shop_id, user_id=user.id, ip=ip,
                detail={"two_factor": True})
    await start_session(session, user, shop_id, request, response)
    return {"ok": True}


@router.post("/2fa/setup")
async def two_factor_setup(body: TwoFactorSetupIn, request: Request,
                           auth: AuthDep, session: SessionDep):
    """Begin TOTP setup. The secret is shown once for the authenticator
    app (manual entry or its QR scan of the otpauth URL) and only becomes
    active after /2fa/confirm proves the app has it."""
    enforce(f"2fa-setup:{auth.user.id}", 5, 900)
    if auth.user.totp_enabled:
        raise AppError("Two-factor is already on. Turn it off first to re-set it up.",
                       code="two_factor_already_on")
    if not await verify_password(body.current_password, auth.user.password):
        raise AppError("Your current password is incorrect.", code="wrong_password")
    secret, url = totp.begin_setup(auth.user)
    await audit(session, "auth.two_factor_setup_started", shop_id=auth.shop.id,
                user_id=auth.user.id, ip=client_ip(request))
    return {"secret": secret, "otpauth_url": url}


@router.post("/2fa/confirm")
async def two_factor_confirm(body: TwoFactorCodeIn, request: Request,
                             auth: AuthDep, session: SessionDep):
    enforce(f"2fa-confirm:{auth.user.id}", 6, 300)
    codes = totp.confirm_setup(auth.user, body.code)
    if codes is None:
        raise AppError("That code is incorrect. Check the app and try again.",
                       code="two_factor_code_invalid")
    await audit(session, "auth.two_factor_enabled", shop_id=auth.shop.id,
                user_id=auth.user.id, ip=client_ip(request))
    # Shown exactly once; only hashes are stored.
    return {"ok": True, "recovery_codes": codes}


@router.post("/2fa/disable")
async def two_factor_disable(body: TwoFactorDisableIn, request: Request,
                             auth: AuthDep, session: SessionDep):
    enforce(f"2fa-disable:{auth.user.id}", 5, 900)
    if not auth.user.totp_enabled:
        return {"ok": True}
    if not await verify_password(body.current_password, auth.user.password):
        raise AppError("Your current password is incorrect.", code="wrong_password")
    if not totp.check_user_code(auth.user, body.code):
        raise AppError("That code is incorrect.", code="two_factor_code_invalid")
    totp.disable(auth.user)
    await end_other_sessions(session, auth.user.id, keep_hash=auth.session_hash)
    await audit(session, "auth.two_factor_disabled", shop_id=auth.shop.id,
                user_id=auth.user.id, ip=client_ip(request))
    return {"ok": True}


@router.post("/logout")
async def logout(request: Request, response: Response, session: SessionDep):
    try:
        from app.modules.users.deps import load_auth

        auth = await load_auth(session, request, allow_unapproved=True)
        await audit(session, "auth.logout", shop_id=auth.shop.id,
                    user_id=auth.user.id, ip=client_ip(request))
    except AppError:
        pass  # signing out an already-dead session is still fine
    await end_session(session, request, response)
    return {"ok": True}


@router.get("/me")
async def me(auth: AuthAnyDep):
    return me_payload(auth)


@router.post("/password")
async def change_password(
    body: ChangePasswordIn, request: Request, auth: AuthDep, session: SessionDep
):
    enforce(f"password:{auth.user.id}", 5, 900)
    if not await verify_password(body.current_password, auth.user.password):
        raise AppError("Your current password is incorrect.", code="wrong_password")
    validate_new_password(body.new_password, auth.user.email)
    await session.execute(
        update(User)
        .where(User.id == auth.user.id)
        .values(password=await hash_password(body.new_password))
    )
    # Every other browser is signed out, in case the old password was known.
    await end_other_sessions(session, auth.user.id, keep_hash=auth.session_hash)
    await audit(
        session,
        "auth.password_changed",
        shop_id=auth.shop.id,
        user_id=auth.user.id,
        ip=client_ip(request),
    )
    return {"ok": True}


@router.post("/forgot-password")
async def forgot_password(body: ForgotPasswordIn, request: Request, session: SessionDep):
    ip = client_ip(request)
    email = normalize_email(body.email)
    enforce(f"forgot-ip:{ip}", 10, 3600)
    enforce(f"forgot-email:{email}", 3, 3600)
    user = await get_user_by_email(session, email)
    if user is not None and user.is_active:
        token = await create_reset_token(session, user)
        await audit(session, "auth.password_reset_requested", user_id=user.id, ip=ip)
        await session.commit()  # token must exist before the email is opened
        await send_reset_email(user.email, token)
    # Same answer whether or not the account exists (no user enumeration),
    # and the token is never in the response.
    return {"ok": True,
            "message": "If an account exists for that email, a reset link is on its way."}


@router.post("/reset-password")
async def reset_password(body: ResetPasswordIn, request: Request, session: SessionDep):
    enforce(f"reset-ip:{client_ip(request)}", 10, 3600)
    user = await consume_reset_token(session, body.token)
    if user is None:
        raise AppError("This reset link is invalid or has expired. Request a new one.",
                       code="reset_token_invalid")
    # Weak password raises -> transaction rolls back -> token stays usable.
    validate_new_password(body.new_password, user.email)
    await session.execute(
        update(User).where(User.id == user.id)
        .values(password=await hash_password(body.new_password))
    )
    # A reset signs out every browser, in case the old password was known.
    await end_other_sessions(session, user.id)
    await audit(session, "auth.password_reset", user_id=user.id, ip=client_ip(request))
    return {"ok": True}


@router.get("/google/config")
async def google_config():
    return {"enabled": google_oauth.configured()}


@router.get("/google/start")
async def google_start(request: Request):
    enforce(f"google-ip:{client_ip(request)}", 20, 3600)
    return RedirectResponse(google_oauth.start_url(), status_code=302)


@router.get("/google/callback")
async def google_callback(code: str, state: str, request: Request,
                          session: SessionDep):
    ip = client_ip(request)
    enforce(f"google-ip:{ip}", 20, 3600)
    if not google_oauth.read_state(state):
        return RedirectResponse("/app?google_error=state", status_code=302)
    try:
        profile = await google_oauth.fetch_profile(code)
    except AppError:
        return RedirectResponse("/app?google_error=google", status_code=302)
    if not profile["email"] or not profile["email_verified"]:
        return RedirectResponse("/app?google_error=unverified", status_code=302)
    user = await get_user_by_email(session, profile["email"])
    if user is not None and not user.is_active:
        return RedirectResponse("/app?google_error=inactive", status_code=302)
    if (user is not None and user.approval_status == ApprovalStatus.REJECTED
            and not is_approved(user)):
        return RedirectResponse("/app?google_error=rejected", status_code=302)
    if user is None:
        if not settings.ALLOW_SIGNUP:
            return RedirectResponse("/app?google_error=closed", status_code=302)
        # Random unusable password: Google accounts sign in with Google, or
        # set a password later through forgot-password.
        user = await create_user(session, profile["name"] or profile["email"],
                                 profile["email"], new_token(32),
                                 approval_status=initial_approval(profile["email"]))
        shop_name = clean_text(profile["name"], 120)
        shop = await create_shop(
            session, f"{shop_name}'s shop" if shop_name else "My shop", user)
        await audit(session, "auth.google_signup", shop_id=shop.id,
                    user_id=user.id, ip=ip,
                    detail={"approval_status": user.approval_status.value})
        membership_shop_id = shop.id
    else:
        membership = await first_membership(session, user.id)
        if membership is None:
            return RedirectResponse("/app?google_error=noshop", status_code=302)
        await audit(session, "auth.google_login", shop_id=membership.shop_id,
                    user_id=user.id, ip=ip)
        membership_shop_id = membership.shop_id
    if user.totp_enabled:
        response = RedirectResponse("/app?two_factor=1", status_code=302)
        await start_two_factor_challenge(session, user, membership_shop_id, response)
        await audit(session, "auth.two_factor_challenged",
                    shop_id=membership_shop_id, user_id=user.id, ip=ip,
                    detail={"via": "google"})
        return response
    response = RedirectResponse("/app", status_code=302)
    await start_session(session, user, membership_shop_id, request, response)
    return response
