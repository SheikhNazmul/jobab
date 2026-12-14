"""Deterministic lead/complaint capture, independent of the LLM.

Root cause of empty Leads/Complaints pages: creation depended entirely on
the model choosing save_customer_lead / report_complaint, the prompt never
told it to, and the complaint guard stops the reply before the LLM runs —
so report_complaint was unreachable for exactly the messages it exists for.

This module runs on every inbound message before the guard/LLM: a phone
number, order/booking/route intent creates (or updates) a lead; complaint
language creates an open complaint. Deduped per conversation.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.utils import BANGLA_DIGITS, normalize_phone
from app.modules.crm import service as crm
from app.modules.crm.models import Complaint, ComplaintStatus, Lead

log = logging.getLogger("app.agent.capture")

_PHONE_CANDIDATE = re.compile(r"(?:\+?880|0)?[\s\-]?1[3-9](?:[\s\-]?\d){8}")

_ORDER_INTENT = re.compile(
    r"(order|অর্ডার|booking|বুকিং|book korte|reserve|confirm kor|কনফার্ম|"
    r"kinbo|কিনব|kinte chai|nibo|নিব|nite chai|lagbe|লাগবে|chai\b|চাই|"
    r"vara|ভাড়া|rent|gari lagbe|গাড়ি লাগবে|jete chai|যেতে চাই|jabo|যাব|"
    r"pickup|পিকআপ|delivery (dao|den|chai)|pathao|পাঠাও|"
    r"\bfrom\b.+\bto\b|থেকে.+(যাব|যেতে|পর্যন্ত)|\bto\b.+(jabo|jete))",
    re.I,
)

_COMPLAINT = re.compile(
    r"(refund|টাকা ফেরত|taka ferot|ferot dao|complaint|অভিযোগ|ovijog|"
    r"protarona|প্রতারণা|scam|fraud|thokaiso|ঠকাইছ|baje|বাজে|kharap|খারাপ|"
    r"valo na|ভালো না|problem|সমস্যা|somossa|ashe nai|আসে নাই|pai nai|পাই নাই|"
    r"pelam na|deri|দেরি|late ho|wrong|ভুল|vul|damaged|nosto|নষ্ট|broken|"
    r"birokto|বিরক্ত|rag|রাগ|angry|disappointed|service kharap|"
    r"reply (dao na|den na|pacchi na)|উত্তর পাচ্ছি না|confirm hoyni|হয়নি)",
    re.I,
)


@dataclass
class CaptureResult:
    lead_id: Any = None
    complaint_id: Any = None
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


def extract_phone(text: str) -> str:
    t = (text or "").translate(BANGLA_DIGITS)
    for match in _PHONE_CANDIDATE.finditer(t):
        phone = normalize_phone(match.group(0))
        if phone:
            return phone
    return ""


def is_order_intent(text: str) -> bool:
    return bool(_ORDER_INTENT.search(text or ""))


def is_complaint(text: str) -> bool:
    return bool(_COMPLAINT.search(text or ""))


async def ensure_crm_capture(
    session: AsyncSession, shop: Any, conversation: Any, contact: Any, text: str,
    context: str = "",
) -> CaptureResult:
    """Create/update lead + complaint rows for one inbound message.

    Never raises into the reply loop: CRM capture must not block a reply.
    """
    result = CaptureResult()
    text = (text or "").strip()
    if not text:
        return result
    try:
        phone = extract_phone(text) or extract_phone(context)
        if phone and contact is not None and not getattr(contact, "phone", ""):
            contact.phone = phone[:32]

        if phone or is_order_intent(text):
            lead = await session.scalar(
                select(Lead)
                .where(Lead.shop_id == shop.id,
                       Lead.conversation_id == conversation.id)
                .order_by(Lead.created_at.desc())
                .limit(1)
            )
            interest = " | ".join(p for p in (context.strip(), text) if p)[:2000]
            if lead is None:
                lead = await crm.save_lead(
                    session, shop.id,
                    name=getattr(contact, "name", "") or "",
                    phone=phone or getattr(contact, "phone", "") or "",
                    interest=interest,
                    conversation_id=conversation.id,
                    contact_id=getattr(contact, "id", None),
                )
                result.events.append(("lead", crm.lead_dict(lead)))
            else:
                if phone and not lead.phone:
                    lead.phone = phone[:32]
                if getattr(contact, "name", "") and not lead.name:
                    lead.name = contact.name[:160]
                if text and text not in (lead.interest or ""):
                    lead.interest = f"{lead.interest} | {text}".strip(" |")[-2000:]
                await session.flush()
            result.lead_id = lead.id

        if is_complaint(text):
            complaint = await session.scalar(
                select(Complaint)
                .where(Complaint.shop_id == shop.id,
                       Complaint.conversation_id == conversation.id,
                       Complaint.status == ComplaintStatus.OPEN)
                .order_by(Complaint.created_at.desc())
                .limit(1)
            )
            if complaint is None:
                complaint = await crm.open_complaint(
                    session, shop.id, text[:2000],
                    conversation_id=conversation.id,
                    contact_id=getattr(contact, "id", None),
                )
                result.events.append(("complaint", crm.complaint_dict(complaint)))
            result.complaint_id = complaint.id
    except Exception:  # noqa: BLE001 - capture must never block the reply
        log.exception("CRM capture failed on conversation %s", conversation.id)
    return result
