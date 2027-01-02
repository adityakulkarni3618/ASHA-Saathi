"""Create SYNTHETIC demo data: one PHC, villages, two ASHAs, an officer, an admin and ~20 women
with realistic visit histories. Never use real people's data here.

    python -m app.seed            # idempotent: does nothing if users already exist
"""
import random
import uuid
from datetime import timedelta

from sqlalchemy import select

from . import services
from .db import Base, SessionLocal, engine, utcnow
from .models import PHC, Referral, User, Village
from .security import encrypt, hash_password, new_code, subject_hash

PASSWORD = "demo1234"
FIRST_NAMES = ["Sunita", "Meena", "Kavita", "Rekha", "Anita", "Savita", "Pooja", "Lata", "Mangal", "Shobha",
               "Jyoti", "Archana", "Vaishali", "Sarika", "Rani", "Priya", "Sheetal", "Mayuri", "Asha", "Nanda"]


def _user(db, username, name, role, phc_id, phone, lang):
    u = User(username=username, password_hash=hash_password(PASSWORD), full_name=name, role=role, phc_id=phc_id,
             phone_enc=encrypt(phone), phone_hash=subject_hash(phone) if phone else None, language=lang)
    db.add(u)
    db.flush()
    return u


def seed(db) -> dict:
    if db.execute(select(User)).first():
        return {"seeded": False}
    rng = random.Random(7)
    phc = PHC(
        name="Demo PHC (synthetic)",
        block="Demo Block",
        district="Demo District",
        coordinator_name="Block Coordinator",
        coordinator_phone_enc=encrypt("9000000099"),
        phc_phone="104",
        fru_name="District Hospital (Demo FRU)",
        fru_phone="102",
        working_hours="24x7 Labor Room · OPD 09:00–17:00",
        blood_bank=True,
    )
    db.add(phc)
    db.flush()
    villages = [Village(name=n, phc_id=phc.id) for n in ("Vadgaon", "Shivapur", "Nimgaon")]
    db.add_all(villages)
    db.flush()
    ashas = [_user(db, "asha1", "Demo ASHA One", "asha", phc.id, "9000000001", "mr"),
             _user(db, "asha2", "Demo ASHA Two", "asha", phc.id, "9000000002", "hi")]
    officer = _user(db, "officer1", "Dr. Demo Officer", "officer", phc.id, "9000000010", "en")
    _user(db, "fru1", "Demo FRU Nurse", "fru_staff", phc.id, "9000000015", "en")
    _user(db, "admin", "Demo Admin", "admin", None, None, "en")

    now = utcnow()
    names = FIRST_NAMES[:]
    rng.shuffle(names)
    scenarios = [  # (bp_sys, bp_dia, hb, symptoms)
        (112, 72, 11.4, []), (118, 76, 10.8, []), (124, 80, 11.0, []), (108, 70, 12.0, []), (132, 86, 10.2, []),
        (146, 94, 9.8, []), (158, 104, 9.0, ["severe_headache"]), (116, 74, 6.4, []), (120, 78, 8.6, []),
        (118, 76, 11.2, ["fever"]), (122, 80, 10.9, ["swelling"]), (116, 70, 11.6, ["vaginal_bleeding"]),
        (126, 82, 11.0, []), (110, 68, 11.8, []), (164, 112, 10.4, ["blurred_vision", "swelling"]),
        (114, 72, None, []), (None, None, None, []), (120, 80, 11.3, ["reduced_fetal_movement"]),
        (128, 84, 10.6, []), (115, 75, 11.9, []),
    ]
    summary = {"women": 0, "visits": 0}
    for i, (sys_, dia, hb, syms) in enumerate(scenarios):
        asha = ashas[i % 2]
        weeks = rng.randint(14, 39)
        woman_op = {
            "client_uuid": str(uuid.uuid4()), "code": new_code(), "display_name": names[i], "age": rng.choice([17, 19, 22, 24, 26, 28, 31, 36]),
            "village_id": villages[i % 3].id, "phone": f"90000{10000 + i}" if i % 3 else None,
            "blood_group": "O-" if i == 5 else ("A+", "B+", "O+", "AB+")[i % 4],
            "birth_plan": {"facility": "Demo PHC" if i % 2 == 0 else "District FRU", "transport_ready": i % 2 == 0, "blood_donor": i % 3 == 0, "mcp_card_ready": True} if weeks >= 28 else None,
            "consent": {"given": True, "method": "assisted" if i % 7 == 0 else "spoken", "language": asha.language if asha.language in ("mr", "hi") else "mr",
                        "read_back_confirmed": True, "given_at": (now - timedelta(days=40)).isoformat()},
        }
        w, _ = services.create_woman(db, asha, woman_op)
        for k, days_ago in enumerate((28, 14, 0)):
            last = k == 2
            op = {
                "client_uuid": str(uuid.uuid4()), "woman_code": w.code, "visit_date": (now - timedelta(days=days_ago, hours=k)).isoformat(),
                "captured_at": (now - timedelta(days=days_ago, hours=k)).isoformat(), "weeks": max(8, weeks - days_ago // 7),
                "bp_sys": sys_ if last else rng.randint(106, 124), "bp_dia": dia if last else rng.randint(68, 80),
                "hb": hb if last else round(rng.uniform(10.5, 12.0), 1), "symptoms": syms if last else [],
                "temp_c": 38.6 if (last and i == 9) else None,
                "spo2": 93 if (last and i == 6) else None,
                "urine_protein": "+1" if (last and i == 5) else None,
                "entered_via": "app", "readback_confirmed": True,
            }
            services.record_visit(db, asha, op)
            summary["visits"] += 1
        if i == 0:  # Demo HBNC LBW newborn progression
            services.record_delivery(db, asha, {"woman_code": w.code, "delivery_date": (now - timedelta(days=3)).isoformat(), "delivery_outcome": "live_birth", "birth_weight_kg": 2.1})
            services.record_visit(db, asha, {
                "client_uuid": str(uuid.uuid4()), "woman_code": w.code, "visit_type": "pnc", "postpartum_days": 3,
                "bp_sys": 114, "bp_dia": 74, "hb": 11.1, "baby_weight_kg": 2.15, "baby_temp_c": 36.8, "baby_resp_rate": 42,
                "kmc_started": True, "birth_doses_given": ["bcg", "opv0"], "entered_via": "app", "readback_confirmed": True,
            })
            summary["visits"] += 1
        summary["women"] += 1
    db.flush()

    pending = db.execute(select(Referral).where(Referral.status == "pending").order_by(Referral.id)).scalars().all()
    if len(pending) >= 3:
        services.decide_referral(db, officer, pending[0].id, "approve", "Come to PHC today; MO informed.")
        services.decide_referral(db, officer, pending[1].id, "reject", "Repeat BP in 2 hours, normal on recheck.")
        pending[-1].due_at = now - timedelta(minutes=45)  # one overdue case to demonstrate escalation
    db.commit()
    return {"seeded": True, **summary, "password": PASSWORD}


if __name__ == "__main__":
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        print(seed(s))
        print("Logins (password %s): asha1, asha2, officer1, fru1, admin" % PASSWORD)
