"""Owner approval: new signups wait, existing users and owner do not."""
import asyncio
from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.core.errors import Forbidden
from app.modules.admin.router import router as admin_router
from app.modules.users import deps, service
from app.modules.users.models import ApprovalStatus, User
from app.modules.users.router import me_payload
from app.modules.users.router import router as auth_router

settings = get_settings()


@pytest.fixture(autouse=True)
def _schema():
    yield


@pytest.fixture
def admin_email(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_EMAIL", "owner@example.com")
    return "owner@example.com"


def _user(email, status):
    return User(name="T", email=email, password="x", approval_status=status,
                is_active=True)


def test_new_signup_pending_owner_auto_approved(admin_email):
    assert service.initial_approval("new@shop.com") == ApprovalStatus.PENDING
    assert service.initial_approval(" Owner@Example.com ") == ApprovalStatus.APPROVED


def test_existing_default_and_owner_always_approved(admin_email):
    # Rows created before this feature / team invites default to approved.
    col = User.__table__.c.approval_status
    assert col.default.arg == ApprovalStatus.APPROVED
    assert col.server_default.arg == "approved"  # existing rows stay approved
    assert service.is_approved(_user("old@shop.com", ApprovalStatus.APPROVED))
    assert not service.is_approved(_user("new@shop.com", ApprovalStatus.PENDING))
    assert not service.is_approved(_user("bad@shop.com", ApprovalStatus.REJECTED))
    # Owner can never lock himself out, even if his row says pending.
    assert service.is_approved(_user(admin_email, ApprovalStatus.PENDING))


def test_me_payload_reports_status(admin_email):
    shop = SimpleNamespace(id="s", name="Shop", plan="trial", credits_total=10,
                           credits_used=0, period_ends_at=None)
    for status, expected in [(ApprovalStatus.PENDING, "pending"),
                             (ApprovalStatus.REJECTED, "rejected")]:
        auth = deps.AuthContext(user=_user("new@shop.com", status), shop=shop,
                                role=SimpleNamespace(value="owner"), session_hash="")
        assert me_payload(auth)["approval_status"] == expected
    auth = deps.AuthContext(user=_user(admin_email, ApprovalStatus.PENDING),
                            shop=shop, role=SimpleNamespace(value="owner"),
                            session_hash="")
    assert me_payload(auth)["approval_status"] == "approved"


def _fake_session(user):
    shop = SimpleNamespace(id="s", is_active=True)
    membership = SimpleNamespace(role="owner")
    sess_row = SimpleNamespace(expires_at=service.utcnow().replace(year=2999),
                               last_seen_at=service.utcnow())

    class FakeResult:
        def first(self):
            return (sess_row, user, shop, membership)

    class FakeSession:
        async def execute(self, stmt):
            return FakeResult()

        async def commit(self):
            pass

    return FakeSession()


def _request():
    return SimpleNamespace(cookies={service.COOKIE_NAME: "tok"})


def test_pending_blocked_from_dashboard_but_me_allowed(admin_email):
    user = _user("new@shop.com", ApprovalStatus.PENDING)
    with pytest.raises(Forbidden) as exc:
        asyncio.run(deps.load_auth(_fake_session(user), _request()))
    assert exc.value.code == "approval_pending"
    ctx = asyncio.run(deps.load_auth(_fake_session(user), _request(),
                                     allow_unapproved=True))
    assert ctx.user is user


def test_rejected_blocked_with_clear_code(admin_email):
    user = _user("bad@shop.com", ApprovalStatus.REJECTED)
    with pytest.raises(Forbidden) as exc:
        asyncio.run(deps.load_auth(_fake_session(user), _request()))
    assert exc.value.code == "approval_rejected"


def test_admin_routes_exist_and_are_admin_only():
    paths = {(r.path, m) for r in admin_router.routes
              for m in getattr(r, "methods", set())}
    assert ("/api/admin/pending-users", "GET") in paths
    assert ("/api/admin/users/{user_id}/approve", "POST") in paths
    assert ("/api/admin/users/{user_id}/reject", "POST") in paths
    for r in admin_router.routes:
        if "pending" in r.path or "/users/" in r.path:
            calls = [d.call for d in r.dependant.dependencies]
            assert deps.require_admin in calls, r.path


def test_signup_routes_use_initial_approval():
    import inspect

    from app.modules.users import router as users_router
    src = inspect.getsource(users_router.signup)
    assert "initial_approval" in src
    src = inspect.getsource(users_router.google_callback)
    assert "initial_approval" in src and "rejected" in src
    # /me and logout stay reachable for pending users.
    me_route = next(r for r in auth_router.routes if r.path == "/api/auth/me")
    assert deps.get_auth_any in [d.call for d in me_route.dependant.dependencies]
