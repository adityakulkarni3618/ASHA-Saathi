"""Inbound IVR (voice call / DTMF) webhook for feature phones without data or literacy barriers.

Supports Exotel/Twilio-style voice gateways (JSON or TwiML XML via `?format=twiml`), protected
by `X-Webhook-Secret`. Keeps the same safety rules as the app: read-back confirmation before
recording (`confirm=1`), idempotent `call_sid` de-duplication, and zero clinical detail in status
responses.

DTMF screening map (`digits` string):
- `1`: Severe bleeding / convulsions / unconscious (critical danger signs)
- `2`: Severe headache / blurred vision / swelling (pre-eclampsia danger signs)
- `3`: Reduced baby movement / leaking fluid / labour pain
- `4`: Fever / severe vomiting
- `0` or empty: No danger signs reported
"""
import hashlib
import hmac
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import services
from ..config import get_settings
from ..db import get_db, utcnow
from ..models import User, Woman
from ..schemas import IvrInboundIn
from ..security import normalize_code, normalize_phone, subject_hash, valid_code
from ..services import OpError
from .sms import ADVICE_TXT, LEVEL_TXT, STATUS_TXT

router = APIRouter(prefix="/api/ivr", tags=["ivr"])

_DTMF_SYMPTOMS = {
    "1": ["vaginal_bleeding"],
    "2": ["severe_headache", "blurred_vision", "swelling"],
    "3": ["reduced_fetal_movement"],
    "4": ["fever"],
    "5": ["convulsions"],
    "6": ["leaking_fluid"],
    "7": ["labour_pain"],
    "8": ["heavy_postpartum_bleeding"],
    "9": ["newborn_danger"],
}
_VOICE_LANG = {"mr": "mr-IN", "hi": "hi-IN", "en": "en-IN"}
_PROMPTS = {
    "mr": {
        "welcome": "आशा साथी मध्ये आपले स्वागत आहे. भेटीची नोंद करण्यासाठी 1 दाबा. स्थिती पाहण्यासाठी 2 दाबा. परवानगी मागे घेण्यासाठी 3 दाबा.",
        "unregistered": "हा नंबर नोंदणीकृत आशा कार्यकर्तीचा नाही. कृपया PHC शी संपर्क साधा.",
        "bad_code": "महिलेचा कोड सापडला नाही. कृपया 8 अंकी कोड तपासा.",
        "readback": "तुम्ही नोंदवलेली लक्षणे: {syms}. जतन करण्यासाठी 1 दाबा, रद्द करण्यासाठी 2 दाबा.",
        "none": "कोणतीही धोक्याची लक्षणे नाहीत",
        "saved": "नोंद झाली. निकाल: {level}. {advice}.",
        "status": "सद्य स्थिती: {status}.",
        "withdrawn": "तुमची सर्व माहिती कायमची पुसली गेली आहे.",
        "denied": "ही कृती फक्त नोंदणीकृत नंबरवरूनच करता येईल.",
    },
    "hi": {
        "welcome": "आशा साथी में आपका स्वागत है। विज़िट दर्ज करने के लिए 1 दबाएँ। स्थिति जानने के लिए 2 दबाएँ। अनुमति वापस लेने के लिए 3 दबाएँ।",
        "unregistered": "यह नंबर पंजीकृत आशा कार्यकर्ता का नहीं है। कृपया PHC से संपर्क करें।",
        "bad_code": "महिला का कोड नहीं मिला। कृपया 8 अक्षरों का कोड जाँचें।",
        "readback": "आपने ये लक्षण चुने: {syms}. सेव करने के लिए 1 दबाएँ, रद्द करने के लिए 2 दबाएँ।",
        "none": "कोई ख़तरे का संकेत नहीं",
        "saved": "विज़िट दर्ज हुई। नतीजा: {level}. {advice}.",
        "status": "वर्तमान स्थिति: {status}.",
        "withdrawn": "आपकी सारी जानकारी हमेशा के लिए मिटा दी गई है।",
        "denied": "यह कार्य केवल पंजीकृत फ़ोन नंबर से ही हो सकता है।",
    },
    "en": {
        "welcome": "Welcome to ASHA Saathi. Press 1 to record a visit, 2 to check status, or 3 to withdraw consent.",
        "unregistered": "This phone number is not registered as an ASHA worker.",
        "bad_code": "Woman code not found. Please check the 8-character code.",
        "readback": "You selected: {syms}. Press 1 to confirm and save, or 2 to cancel.",
        "none": "no danger signs",
        "saved": "Visit recorded. Result: {level}. {advice}.",
        "status": "Current status: {status}.",
        "withdrawn": "All your data has been permanently deleted.",
        "denied": "Please call from the registered phone number or ask your ASHA.",
    },
}


def _find_asha(db: Session, phone: str | None) -> User | None:
    if not phone:
        return None
    return db.execute(select(User).where(User.phone_hash == subject_hash(phone), User.active.is_(True))).scalar_one_or_none()


def _reply(payload: dict, lang: str, fmt: str, gather: bool = False):
    if fmt == "twiml":
        vlang = _VOICE_LANG.get(lang, "en-IN")
        say = f'<Say language="{vlang}">{escape(payload["say"])}</Say>'
        inner = f'<Gather numDigits="1" timeout="8">{say}</Gather>' if gather else say
        return Response(content=f'<?xml version="1.0" encoding="UTF-8"?><Response>{inner}</Response>', media_type="application/xml")
    return payload


@router.post("/inbound")
def inbound(
    body: IvrInboundIn,
    format: str = Query(default="json", pattern="^(json|twiml)$"),
    x_webhook_secret: str = Header(default=""),
    db: Session = Depends(get_db),
):
    expected = get_settings().sms_webhook_secret
    if not expected or not hmac.compare_digest(x_webhook_secret, expected):
        raise HTTPException(401, "Bad webhook secret")

    sender = normalize_phone(body.caller)
    asha = _find_asha(db, sender)
    lang = body.lang if body.lang in _PROMPTS else (asha.language if asha and asha.language in _PROMPTS else "mr")
    p = _PROMPTS[lang]

    if body.action == "welcome":
        return _reply({"action": "welcome", "lang": lang, "say": p["welcome"]}, lang, format, gather=True)

    code = normalize_code(body.code)
    if not valid_code(code):
        return _reply({"action": body.action, "lang": lang, "ok": False, "say": p["bad_code"]}, lang, format)

    w = db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none()
    if body.action == "status":
        if w is None:
            return _reply({"action": "status", "lang": lang, "ok": False, "say": p["bad_code"]}, lang, format)
        st = services.status_label(w)
        loc_st = STATUS_TXT.get(lang, STATUS_TXT["en"]).get(st, st)
        return _reply({"action": "status", "lang": lang, "ok": True, "status": st, "say": p["status"].format(status=loc_st)}, lang, format)

    if body.action == "withdraw":
        if w is None:
            return _reply({"action": "withdraw", "lang": lang, "ok": True, "say": p["withdrawn"]}, lang, format)
        own_phone = sender is not None and w.phone_hash == subject_hash(sender)
        by_her_asha = asha is not None and asha.id == w.asha_id
        if not (own_phone or by_her_asha):
            return _reply({"action": "withdraw", "lang": lang, "ok": False, "say": p["denied"]}, lang, format)
        services.withdraw_consent(db, asha if by_her_asha else None, w, "ivr")
        db.commit()
        return _reply({"action": "withdraw", "lang": lang, "ok": True, "say": p["withdrawn"]}, lang, format)

    # action == "screen"
    if asha is None or asha.role != "asha":
        return _reply({"action": "screen", "lang": lang, "ok": False, "say": p["unregistered"]}, lang, format)
    if w is None or w.asha_id != asha.id:
        return _reply({"action": "screen", "lang": lang, "ok": False, "say": p["bad_code"]}, lang, format)

    syms: list[str] = []
    for ch in body.digits:
        for s in _DTMF_SYMPTOMS.get(ch, []):
            if s not in syms:
                syms.append(s)

    if body.confirm != "1":
        sym_txt = ", ".join(s.replace("_", " ") for s in syms) if syms else p["none"]
        return _reply(
            {
                "action": "readback",
                "lang": lang,
                "needs_confirm": True,
                "symptoms": syms,
                "say": p["readback"].format(syms=sym_txt),
            },
            lang,
            format,
            gather=True,
        )

    call_key = body.call_sid or f"{sender}|{code}|{body.digits}|{utcnow().date()}"
    op = {
        "client_uuid": "ivr-" + hashlib.sha256(call_key.encode()).hexdigest()[:40],
        "woman_code": code,
        "visit_type": body.visit_type,
        "postpartum_days": body.postpartum_days,
        "bp_sys": body.bp_sys,
        "bp_dia": body.bp_dia,
        "hb": body.hb,
        "weeks": body.weeks,
        "symptoms": syms,
        "entered_via": "ivr",
        "readback_confirmed": True,
    }
    try:
        v, created = services.record_visit(db, asha, op)
        db.commit()
    except OpError as e:
        db.rollback()
        return _reply({"action": "screen", "lang": lang, "ok": False, "say": e.message}, lang, format)
    services.dispatch_outbox(db)
    lvl = "high" if v.uncertain and v.risk_level == "low" else v.risk_level
    say = p["saved"].format(level=LEVEL_TXT[lang][lvl], advice=ADVICE_TXT[v.advice][lang])
    return _reply(
        {
            "action": "screen",
            "lang": lang,
            "ok": True,
            "duplicate": not created,
            "risk_level": v.risk_level,
            "advice": v.advice,
            "say": say,
        },
        lang,
        format,
    )
