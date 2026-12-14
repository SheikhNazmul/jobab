"""Role permission matrix: route dependencies enforce shop roles."""
import pytest

from app.modules.admin.router import router as admin_r
from app.modules.analytics.router import router as analytics_r
from app.modules.channels.router import router as channels_r
from app.modules.crm.router import router as crm_r
from app.modules.inbox.router import router as inbox_r
from app.modules.orders.router import router as orders_r
from app.modules.shops.models import Role
from app.modules.shops.router import router as shops_r

ROUTERS = [admin_r, analytics_r, channels_r, crm_r, inbox_r, orders_r, shops_r]


@pytest.fixture(autouse=True)
def _schema():
    yield


def dep_roles(path, method):
    for r in [x for rt in ROUTERS for x in rt.routes]:
        if getattr(r, "path", "") == path and method in getattr(r, "methods", set()):
            return r
    raise AssertionError(path)


def allowed(path, method):
    """Roles allowed by the route's require_roles dependency (closure)."""
    route = dep_roles(path, method)
    for d in route.dependant.dependencies:
        fn = d.call
        cells = fn.__closure__ or []
        for c in cells:
            v = c.cell_contents
            if isinstance(v, tuple) and v and isinstance(v[0], Role):
                return set(v)
    return None  # AuthDep only = any member


def test_role_values():
    assert {r.value for r in Role} >= {"owner", "moderator", "ads_specialist"}


def test_ads_specialist_read_only():
    assert allowed("/api/analytics/overview", "GET") is None
    assert allowed("/api/orders", "GET") is None
    assert allowed("/api/leads", "GET") is None
    for path, method in [("/api/conversations", "GET"),
                         ("/api/conversations/{convo_id}/reply", "POST"),
                         ("/api/orders", "POST"), ("/api/leads/{lead_id}", "PATCH"),
                         ("/api/shop/settings", "PUT"), ("/api/shop/team", "POST"),
                         ("/api/channels", "GET"), ("/api/comments", "GET")]:
        roles = allowed(path, method)
        assert roles is not None and Role.ADS_SPECIALIST not in roles, (path, method)


def test_moderator_scope():
    assert Role.MODERATOR in allowed("/api/conversations/{convo_id}/reply", "POST")
    assert Role.MODERATOR in allowed("/api/orders", "POST")
    assert Role.MODERATOR in allowed("/api/comments", "GET")
    for path, method in [("/api/shop/settings", "PUT"), ("/api/shop/settings", "GET"),
                         ("/api/channels", "GET"), ("/api/shop/team", "POST"),
                         ("/api/shop/team/{membership_id}", "DELETE"),
                         ("/api/shop/usage", "GET")]:
        assert allowed(path, method) == {Role.OWNER}, (path, method)


def test_admin_routes_exist():
    for path, method in [("/api/admin/shops", "GET"),
                         ("/api/admin/shops/{shop_id}/credits", "POST"),
                         ("/api/admin/shops/{shop_id}/active", "POST")]:
        dep_roles(path, method)
