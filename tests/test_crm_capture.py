"""Deterministic lead/complaint capture. No DB needed (fake session)."""

import uuid
from types import SimpleNamespace

import pytest

from app.modules.agent.capture import (
    ensure_crm_capture,
    extract_phone,
    is_complaint,
    is_order_intent,
)
from app.modules.agent.prompt import build_system_prompt
from app.modules.shops.models import Shop
from app.modules.shops.schemas import ShopSettings


@pytest.fixture(autouse=True)
def _schema():
    yield


@pytest.mark.parametrize("text,phone", [
    ("amar number 01838457404", "01838457404"),
    ("+880 1838-457404 e call den", "01838457404"),
    ("০১৮৩৮৪৫৭৪০৪", "01838457404"),
    ("Hiace er vara koto?", ""),
    ("order 12345", ""),
])
def test_extract_phone(text, phone):
    assert extract_phone(text) == phone


@pytest.mark.parametrize("text", [
    "ami order korte chai",
    "Dhaka theke Cox's Bazar jabo, Hiace lagbe",
    "booking confirm koren",
    "eta nibo, delivery dao",
    "গাড়ি লাগবে কাল সকালে",
])
def test_order_intent(text):
    assert is_order_intent(text)


@pytest.mark.parametrize("text", [
    "refund chai, order pai nai",
    "service khub kharap, birokto",
    "delivery ashe nai, deri hocche",
    "অভিযোগ আছে, টাকা ফেরত দাও",
])
def test_complaint(text):
    assert is_complaint(text)


def test_prompt_tells_model_to_capture():
    prompt = build_system_prompt(Shop(name="Test"), ShopSettings())
    assert "save_customer_lead" in prompt and "report_complaint" in prompt


class FakeSession:
    def __init__(self):
        self.rows = []

    async def scalar(self, stmt):
        # Existing-row lookup: return first stored row of the queried table.
        table = stmt.column_descriptions[0]["entity"].__tablename__
        for row in self.rows:
            if row.__tablename__ == table:
                if table == "complaints" and row.status.value != "open":
                    continue
                return row
        return None

    def add(self, row):
        if getattr(row, "id", None) is None:
            row.id = uuid.uuid4()
        if getattr(row, "created_at", None) is None:
            from app.core.utils import utcnow
            row.created_at = utcnow()
        if getattr(row, "status", None) is None:
            from app.modules.crm.models import ComplaintStatus, LeadStatus
            row.status = (LeadStatus.NEW if row.__tablename__ == "leads"
                          else ComplaintStatus.OPEN)
        self.rows.append(row)

    async def flush(self):
        pass


def _ctx():
    shop = SimpleNamespace(id=uuid.uuid4())
    convo = SimpleNamespace(id=uuid.uuid4())
    contact = SimpleNamespace(id=uuid.uuid4(), name="Rahim", phone="")
    return shop, convo, contact


@pytest.mark.asyncio
async def test_phone_creates_lead_and_dedupes():
    session, (shop, convo, contact) = FakeSession(), _ctx()
    r1 = await ensure_crm_capture(session, shop, convo, contact,
                                  "Hiace lagbe, amar number 01838457404")
    assert r1.lead_id and contact.phone == "01838457404"
    r2 = await ensure_crm_capture(session, shop, convo, contact,
                                  "kal sokal 7tay jabo")
    assert r2.lead_id == r1.lead_id
    leads = [r for r in session.rows if r.__tablename__ == "leads"]
    assert len(leads) == 1 and "kal sokal" in leads[0].interest


@pytest.mark.asyncio
async def test_order_intent_without_phone_creates_lead():
    session, (shop, convo, contact) = FakeSession(), _ctx()
    r = await ensure_crm_capture(session, shop, convo, contact,
                                 "Dhaka theke Sylhet jabo, Noah lagbe")
    assert r.lead_id and not r.complaint_id


@pytest.mark.asyncio
async def test_complaint_creates_complaint_and_dedupes():
    session, (shop, convo, contact) = FakeSession(), _ctx()
    r1 = await ensure_crm_capture(session, shop, convo, contact,
                                  "refund chai, service kharap")
    assert r1.complaint_id
    r2 = await ensure_crm_capture(session, shop, convo, contact,
                                  "ekhono taka ferot pai nai")
    assert r2.complaint_id == r1.complaint_id
    complaints = [r for r in session.rows if r.__tablename__ == "complaints"]
    assert len(complaints) == 1


@pytest.mark.asyncio
async def test_plain_greeting_creates_nothing():
    session, (shop, convo, contact) = FakeSession(), _ctx()
    r = await ensure_crm_capture(session, shop, convo, contact,
                                 "Assalamualaikum, kemon achen?")
    assert not r.lead_id and not r.complaint_id and session.rows == []
