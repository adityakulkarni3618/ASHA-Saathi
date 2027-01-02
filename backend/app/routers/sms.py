"""Inbound SMS webhook: the path for basic phones with no data connection.

    VISIT <CODE> BP 150/100 HB 8.5 WK 34 SYM headache bleeding     (from a registered ASHA phone)
    STATUS <CODE>
    WITHDRAW <CODE>                                                (from the woman's phone or her ASHA)

The gateway POSTs {"from": "...", "text": "..."} with the X-Webhook-Secret header and sends our
JSON `reply` back as an SMS."""
import hashlib
import hmac
import re

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import nlu, services
from ..config import get_settings
from ..db import get_db, utcnow
from ..models import User, Woman
from ..schemas import SmsInboundIn
from ..security import normalize_code, normalize_phone, subject_hash, valid_code
from ..services import OpError

router = APIRouter(prefix="/api/sms", tags=["sms"])

HELP = "ASHA Saathi: VISIT <CODE> [PNC <DAY>] BP 150/100 HB 8.5 WK 34 [TEMP 38.6] [PULSE 118] [SPO2 92] [PROT +2] SYM headache | STATUS <CODE> | WITHDRAW <CODE>"
LEVEL_TXT = {
    "mr": {"low": "कमी धोका", "watch": "लक्ष ठेवा", "high": "जास्त धोका"},
    "hi": {"low": "कम जोखिम", "watch": "निगरानी", "high": "उच्च जोखिम"},
    "en": {"low": "LOW risk", "watch": "WATCH", "high": "HIGH risk"},
}
STATUS_TXT = {
    "mr": {"Registered": "नोंदणी झाली", "Received": "मिळाले", "Under review": "तपासणी सुरू", "Referred": "पाठवले (रेफर)", "Reviewed": "तपासले – रेफरल नाही"},
    "hi": {"Registered": "पंजीकृत", "Received": "प्राप्त", "Under review": "जाँच जारी", "Referred": "रेफर किया", "Reviewed": "जाँचा – रेफरल नहीं"},
    "en": {"Registered": "Registered", "Received": "Received", "Under review": "Under review", "Referred": "Referred", "Reviewed": "Reviewed"},
}
ADVICE_TXT = {
    "call_108": {"mr": "त्वरित 108 ला कॉल करा", "hi": "तुरंत 108 कॉल करें", "en": "Call 108 now"},
    "refer_phc": {"mr": "PHC ला पाठवा; अधिकारी तपासत आहेत", "hi": "PHC भेजें; अधिकारी जाँच रहे हैं", "en": "Refer to PHC; officer reviewing"},
    "wait_officer": {"mr": "खात्री नाही; अधिकारी ठरवतील", "hi": "पक्का नहीं; अधिकारी तय करेंगे", "en": "Not sure; officer will decide"},
    "revisit_7d": {"mr": "7 दिवसांत पुन्हा भेट द्या", "hi": "7 दिन में फिर मिलें", "en": "Revisit in 7 days"},
    "routine": {"mr": "नियमित काळजी", "hi": "नियमित देखभाल", "en": "Routine care"},
}


def _find_sender(db: Session, phone: str | None) -> User | None:
    if not phone:
        return None
    return db.execute(select(User).where(User.phone_hash == subject_hash(phone), User.active.is_(True))).scalar_one_or_none()


def _parse_visit(rest: str) -> dict:
    t = rest.upper()
    op: dict = {}
    m = re.search(r"\b(?:PNC(?:\s+DAY)?|DAY)\s*(\d{1,2})\b", t)
    if m:
        op["visit_type"] = "pnc"
        op["postpartum_days"] = int(m.group(1))
    elif re.search(r"\bPNC\b", t):
        op["visit_type"] = "pnc"
    m = re.search(r"BP\s*(\d{2,3})\s*[/ ]\s*(\d{2,3})", t)
    if m:
        op["bp_sys"], op["bp_dia"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"HB\s*(\d{1,2}(?:\.\d)?)", t)
    if m:
        op["hb"] = float(m.group(1))
    m = re.search(r"(?:WK|WKS|WEEKS?)\s*(\d{1,2})", t)
    if m:
        op["weeks"] = int(m.group(1))
    m = re.search(r"TEMP\s*(\d{2,3}(?:\.\d)?)", t)
    if m:
        tv = float(m.group(1))
        if 85 <= tv <= 110:
            op["temp_c"] = round((tv - 32.0) * 5.0 / 9.0, 1)
        elif 34 <= tv <= 43:
            op["temp_c"] = round(tv, 1)
    m = re.search(r"(?:PULSE|HR)\s*(\d{2,3})", t)
    if m:
        pv = int(m.group(1))
        if 35 <= pv <= 220:
            op["pulse"] = pv
    m = re.search(r"(?:SPO2|O2)\s*(\d{2,3})", t)
    if m:
        sv = int(m.group(1))
        if 50 <= sv <= 100:
            op["spo2"] = sv
    m = re.search(r"PROT(?:EIN)?\s*(NIL|TRACE|\+1|\+2|P1|P2)", t)
    if m:
        pmap = {"NIL": "nil", "TRACE": "trace", "+1": "+1", "P1": "+1", "+2": "+2", "P2": "+2"}
        op["urine_protein"] = pmap.get(m.group(1))
    m = re.search(r"SYM\w*\s*(.*)$", rest, flags=re.I)
    op["symptoms"] = nlu.extract_symptoms(m.group(1)) if m else []
    return op


@router.post("/inbound")
def inbound(body: SmsInboundIn, x_webhook_secret: str = Header(default=""), db: Session = Depends(get_db)):
    expected = get_settings().sms_webhook_secret
    if not expected or not hmac.compare_digest(x_webhook_secret, expected):
        raise HTTPException(401, "Bad webhook secret")
    sender = normalize_phone(body.sender)
    parts = body.text.strip().split(None, 2)
    cmd = parts[0].upper() if parts else ""
    code = normalize_code(parts[1]) if len(parts) > 1 else ""
    rest = parts[2] if len(parts) > 2 else ""

    if cmd not in ("VISIT", "STATUS", "WITHDRAW") or not valid_code(code):
        return {"reply": HELP}

    if cmd == "STATUS":
        w = db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none()
        if not w:
            return {"reply": f"{code}: not found"}
        st_en = services.status_label(w)
        lang = w.consent_language if w.consent_language in STATUS_TXT else "en"
        loc = STATUS_TXT[lang].get(st_en, st_en)
        label = f"{st_en} / {loc}" if lang in ("mr", "hi") and loc != st_en else st_en
        return {"reply": f"{code}: {label}"}

    asha = _find_sender(db, sender)

    if cmd == "VISIT":
        if asha is None or asha.role != "asha":
            return {"reply": "This number is not registered as an ASHA phone."}
        op = _parse_visit(rest)
        op.update({
            "woman_code": code, "entered_via": "sms", "readback_confirmed": True,
            # a gateway retry of the same SMS must not create a second visit
            "client_uuid": "sms-" + hashlib.sha256(f"{sender}|{body.text}|{utcnow().date()}".encode()).hexdigest()[:40],
        })
        try:
            v, created = services.record_visit(db, asha, op)
            db.commit()
        except OpError as e:
            db.rollback()
            return {"reply": f"{code}: {e.message}"}
        services.dispatch_outbox(db)
        lang = asha.language if asha.language in LEVEL_TXT else "en"
        lvl = "high" if v.uncertain and v.risk_level == "low" else v.risk_level
        return {"reply": f"{code}: {LEVEL_TXT[lang][lvl]}. {ADVICE_TXT[v.advice][lang]}.", "duplicate": not created}

    # WITHDRAW: the woman herself (her phone matches) or her ASHA
    w = db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none()
    if w is None:
        return {"reply": f"{code}: nothing stored (already erased or unknown)."}
    own_phone = sender is not None and w.phone_hash == subject_hash(sender)
    by_her_asha = asha is not None and asha.id == w.asha_id
    if not (own_phone or by_her_asha):
        return {"reply": "Send WITHDRAW from the phone number registered for this code, or ask your ASHA."}
    services.withdraw_consent(db, asha if by_her_asha else None, w, "sms")
    db.commit()
    return {"reply": f"{code}: your data has been deleted."}
