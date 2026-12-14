"""Smart inbox tab query construction (no DB: compile against Postgres)."""
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.modules.inbox import service as inbox
from app.modules.inbox.models import Conversation


# The DB schema fixture in conftest needs Postgres; these tests only build SQL.
@pytest.fixture(autouse=True)
def _schema():
    yield


def sql(stmt) -> str:
    compiled = stmt.compile(dialect=postgresql.dialect())
    return str(compiled) + " " + repr(compiled.params)


def base(name):
    cond = inbox.filter_condition(name)
    stmt = select(Conversation).where(Conversation.shop_id == uuid.uuid4())
    return sql(stmt.where(cond) if cond is not None else stmt)


def test_all_has_no_condition():
    assert inbox.filter_condition("all") is None


def test_unreplied_open_and_customer_spoke_last():
    q = base("unreplied")
    assert "status =" in q and "'open'" in q and "needs_human" in q
    assert q.count("max(messages.seq)") == 2
    assert "'in'" in q and "'out'" in q


def test_orders_exists_on_conversation_or_contact():
    q = base("orders")
    assert "EXISTS (SELECT orders.id" in q
    assert "orders.conversation_id = conversations.id" in q
    assert "orders.contact_id = conversations.contact_id" in q


def test_tickets_open_complaint_labels_reason():
    q = base("tickets")
    assert "complaints.status =" in q
    assert "labels @>" in q and "complaint" in q and "ticket" in q
    assert "needs_human_reason ILIKE" in q


def test_counts_statement_covers_every_tab():
    q = sql(inbox.counts_statement(uuid.uuid4()))
    for name in inbox.INBOX_FILTERS:
        assert f"AS {name}" in q or f'AS "{name}"' in q


def test_unknown_filter_rejected():
    with pytest.raises(ValueError):
        inbox.filter_condition("bogus")


def test_resolved_and_archived_tabs():
    q = base("resolved")
    assert "'closed'" in q and "'resolved'" in q and "archived" in q
    q = base("archived")
    assert "labels @>" in q and "archived" in q


def test_clean_labels_dedupes_and_bounds():
    assert inbox.clean_labels([" Priority ", "priority", "", "Top Client"]) == [
        "Priority", "Top Client"]
    assert len(inbox.clean_labels([str(i) for i in range(30)])) == 12


def test_fallback_summary_uses_customer_messages():
    from app.modules.inbox.models import Direction, Message

    msgs = [Message(direction=Direction.IN, text="Dam koto?"),
            Message(direction=Direction.OUT, text="500 taka"),
            Message(direction=Direction.IN, text="Order korbo")]
    out = inbox.fallback_summary(msgs)
    assert "Dam koto?" in out and "Order korbo" in out and "500" not in out
    assert inbox.fallback_summary([]) == "No customer messages yet."
