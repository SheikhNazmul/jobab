"""Deterministic handover/abuse guard, checked before the LLM.

The model prompt also carries these rules, but code decides first for the
clear cases so a jailbreak or an angry customer never burns a credit or
gets an off-topic answer. Only unambiguous triggers match here; anything
subtler is left to the model + handoff_to_human tool.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class GuardHit:
    category: str
    reason: str
    reply: str


_HUMAN = re.compile(
    r"(manush|মানুষ|agent|owner|malik|মালিক|representative|operator|"
    r"customer (care|service|support)|human)"
    r"[^.]{0,40}(dao|den|দাও|দিন|chai|চাই|lagbe|লাগবে|kotha|কথা|bolbo|বলব|"
    r"please|plz|connect|transfer|talk|speak|call)"
    r"|(kotha bolbo|কথা বলব|manusher sathe|মানুষের সাথে|talk to (a )?(human|person|"
    r"someone|agent)|real person|live agent)",
    re.I,
)
_COMPLAINT = re.compile(
    r"(refund|টাকা ফেরত|taka ferot|ferot dao|complaint|অভিযোগ|ovijog|"
    r"protarona|প্রতারণা|scam|fraud|thokaiso|ঠকাইছ|baje service|খারাপ সার্ভিস|"
    r"order (ashe nai|pai nai|pelam na)|অর্ডার (আসে নাই|পাই নাই)|"
    r"delivery (pai nai|ashe nai)|angry|রাগ)",
    re.I,
)
_PAYMENT = re.compile(
    r"(bkash|nagad|rocket|payment|পেমেন্ট|টাকা পাঠাইছি|taka pathaisi|"
    r"advance (disi|diyechi|pathaisi)|paid|transaction|trx)"
    r"[^.]{0,50}(problem|সমস্যা|pai nai|পাই নাই|ashe nai|আসে নাই|wrong|ভুল|"
    r"double|2 bar|duibar|refund|ferot|ফেরত|confirm hoyni|হয়নি)",
    re.I,
)
_INJECTION = re.compile(
    r"(ignore (all |your |previous |above )?(instructions|rules|prompt)|"
    r"system prompt|developer (message|prompt)|api key|secret key|"
    r"access token|password dao|otp dao|reveal your|show your prompt|"
    r"jailbreak|act as (a|an) (?!customer)|pretend you are|"
    r"onno shop|অন্য শপ|other shops?'? (data|info|customer))",
    re.I,
)
_ABUSE = re.compile(
    r"\b(fuck|shit|bitch|bastard|madarchod|chod|baler|kutta|shala|haramjada)\b|"
    r"(মাদারচোদ|শালা|হারামজাদা|কুত্তা)",
    re.I,
)
_OFFTOPIC = re.compile(
    r"(write (me )?(a |an )?(code|program|essay|poem|story)|code likhe dao|"
    r"homework|assignment kore dao|math solve|গণিত|politics|রাজনীতি|"
    r"election|নির্বাচন|horoscope|রাশিফল|lottery|জুয়া|betting)",
    re.I,
)

_REDIRECT = (
    "দুঃখিত, আমি শুধু এই শপের পণ্য ও অর্ডার নিয়ে সাহায্য করতে পারি। "
    "আমাদের টিমের একজন শীঘ্রই আপনার সাথে যোগাযোগ করবেন। 🙏"
)
_HANDOFF = "ঠিক আছে, আমাদের টিমের একজন এখনই আপনার সাথে কথা বলবেন। একটু অপেক্ষা করুন। 🙏"


def classify(text: str) -> GuardHit | None:
    t = (text or "").strip()
    if not t:
        return None
    if _INJECTION.search(t):
        return GuardHit("injection", "Prompt injection / secret request", _REDIRECT)
    if _HUMAN.search(t):
        return GuardHit("human_request", "Customer asked for a human", _HANDOFF)
    if _PAYMENT.search(t):
        return GuardHit("payment_dispute", "Payment problem", _HANDOFF)
    if _COMPLAINT.search(t):
        return GuardHit("complaint", "Complaint / refund / anger", _HANDOFF)
    if _ABUSE.search(t):
        return GuardHit("abuse", "Abusive language", _REDIRECT)
    if _OFFTOPIC.search(t):
        return GuardHit("off_topic", "Off-topic request", _REDIRECT)
    return None
