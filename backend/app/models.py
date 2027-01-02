from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, utcnow


class PHC(Base):
    __tablename__ = "phcs"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    block: Mapped[str] = mapped_column(String(80), default="")
    district: Mapped[str] = mapped_column(String(80), default="")
    coordinator_name: Mapped[str] = mapped_column(String(120), default="")
    coordinator_phone_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    sla_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phc_phone: Mapped[str] = mapped_column(String(24), default="")
    fru_name: Mapped[str] = mapped_column(String(120), default="")
    fru_phone: Mapped[str] = mapped_column(String(24), default="")
    working_hours: Mapped[str] = mapped_column(String(120), default="24x7 Labor Room · OPD 09:00–17:00")
    blood_bank: Mapped[bool] = mapped_column(Boolean, default=False)
    duty_status: Mapped[str] = mapped_column(String(20), default="on_duty")  # on_duty | away_fru
    duty_note: Mapped[str] = mapped_column(String(200), default="")
    custom_advice: Mapped[list] = mapped_column(JSON, default=list)


class Village(Base):
    __tablename__ = "villages"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    phc_id: Mapped[int] = mapped_column(ForeignKey("phcs.id"))


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    full_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))  # asha | officer | admin
    phc_id: Mapped[int | None] = mapped_column(ForeignKey("phcs.id"), nullable=True)
    phone_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_hash: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    language: Mapped[str] = mapped_column(String(4), default="mr")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=1)


class Woman(Base):
    __tablename__ = "women"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_uuid: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    code: Mapped[str] = mapped_column(String(8), unique=True, index=True)
    asha_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    phc_id: Mapped[int] = mapped_column(ForeignKey("phcs.id"), index=True)
    village_id: Mapped[int | None] = mapped_column(ForeignKey("villages.id"), nullable=True)
    display_name: Mapped[str] = mapped_column(String(80))  # first name or nickname only
    age: Mapped[int] = mapped_column(Integer)
    phone_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_hash: Mapped[str | None] = mapped_column(String(40), nullable=True)
    abha_ref: Mapped[str | None] = mapped_column(String(40), nullable=True)
    consent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    consent_method: Mapped[str] = mapped_column(String(20), default="spoken")
    consent_language: Mapped[str] = mapped_column(String(4), default="mr")
    assisted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_visit_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_level: Mapped[str | None] = mapped_column(String(10), nullable=True)
    last_uncertain: Mapped[bool] = mapped_column(Boolean, default=False)
    next_visit_due: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery_outcome: Mapped[str | None] = mapped_column(String(24), nullable=True)
    birth_weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    gravida: Mapped[int | None] = mapped_column(Integer, nullable=True)
    high_risk_history: Mapped[bool] = mapped_column(Boolean, default=False)
    td_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ifa_tablets: Mapped[int] = mapped_column(Integer, default=0)
    birth_doses: Mapped[list | None] = mapped_column(JSON, default=list)
    family_phone_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    baby_weights: Mapped[list | None] = mapped_column(JSON, default=list)
    immunisations: Mapped[list | None] = mapped_column(JSON, default=list)
    blood_group: Mapped[str | None] = mapped_column(String(8), nullable=True)
    edd_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    missed_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)
    missed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    birth_plan: Mapped[dict | None] = mapped_column(JSON, default=dict)

    visits: Mapped[list["Visit"]] = relationship(
        back_populates="woman", cascade="all, delete-orphan", order_by="Visit.visit_date.desc()"
    )
    village: Mapped["Village | None"] = relationship()
    asha: Mapped["User"] = relationship(foreign_keys=[asha_id])


class Visit(Base):
    __tablename__ = "visits"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_uuid: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    woman_id: Mapped[int] = mapped_column(ForeignKey("women.id", ondelete="CASCADE"), index=True)
    asha_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    visit_date: Mapped[datetime] = mapped_column(DateTime)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    visit_type: Mapped[str] = mapped_column(String(8), default="anc")  # anc | pnc
    postpartum_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weeks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bp_sys: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bp_dia: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hb: Mapped[float | None] = mapped_column(Float, nullable=True)
    temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    pulse: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spo2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    urine_protein: Mapped[str | None] = mapped_column(String(10), nullable=True)
    baby_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    baby_resp_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kmc_started: Mapped[bool] = mapped_column(Boolean, default=False)
    jaundice_seen: Mapped[bool] = mapped_column(Boolean, default=False)
    baby_weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    immunisations_given: Mapped[list | None] = mapped_column(JSON, default=list)
    attachment_b64: Mapped[str | None] = mapped_column(Text, nullable=True)
    symptoms: Mapped[list] = mapped_column(JSON, default=list)
    entered_via: Mapped[str] = mapped_column(String(10), default="app")  # app | voice | sms | ivr
    readback_confirmed: Mapped[bool] = mapped_column(Boolean, default=True)
    assisted: Mapped[bool] = mapped_column(Boolean, default=False)
    ifa_given: Mapped[int | None] = mapped_column(Integer, nullable=True)
    td_dose: Mapped[str | None] = mapped_column(String(12), nullable=True)
    calcium_given: Mapped[bool] = mapped_column(Boolean, default=False)
    birth_doses_given: Mapped[list | None] = mapped_column(JSON, default=list)
    notes: Mapped[str] = mapped_column(Text, default="")

    risk_level: Mapped[str] = mapped_column(String(10))
    risk_score: Mapped[int] = mapped_column(Integer)
    confidence: Mapped[int] = mapped_column(Integer)  # 0-100
    uncertain: Mapped[bool] = mapped_column(Boolean, default=False)
    critical: Mapped[bool] = mapped_column(Boolean, default=False)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    advice: Mapped[str] = mapped_column(String(30), default="routine")
    engine_version: Mapped[str] = mapped_column(String(20), default="")

    woman: Mapped["Woman"] = relationship(back_populates="visits")
    referral: Mapped["Referral | None"] = relationship(
        back_populates="visit", cascade="all, delete-orphan", uselist=False
    )


class Referral(Base):
    __tablename__ = "referrals"
    id: Mapped[int] = mapped_column(primary_key=True)
    visit_id: Mapped[int] = mapped_column(ForeignKey("visits.id", ondelete="CASCADE"), unique=True)
    woman_id: Mapped[int] = mapped_column(ForeignKey("women.id", ondelete="CASCADE"), index=True)
    phc_id: Mapped[int] = mapped_column(ForeignKey("phcs.id"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | approved | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    due_at: Mapped[datetime] = mapped_column(DateTime)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, default="")
    external_ref: Mapped[str | None] = mapped_column(String(60), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(24), nullable=True)  # awaiting_arrival | arrived | treated_phc | referred_fru | delivered | lost_to_followup
    outcome_note: Mapped[str] = mapped_column(Text, default="")
    outcome_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    outcome_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    transport_status: Mapped[str] = mapped_column(String(20), default="none")  # none | requested | assigned | en_route | arrived
    transport_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ambulance_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    teleconsult_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fru_token: Mapped[str | None] = mapped_column(String(48), nullable=True, index=True)

    visit: Mapped["Visit"] = relationship(back_populates="referral")
    woman: Mapped["Woman"] = relationship()


class ConsentRecord(Base):
    """Evidence of consent. Deliberately has no foreign key to the woman: when she withdraws, her
    data is erased but proof that consent was given and later withdrawn stays, pseudonymised."""

    __tablename__ = "consent_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_hash: Mapped[str] = mapped_column(String(40), index=True)
    event: Mapped[str] = mapped_column(String(12))  # given | withdrawn
    method: Mapped[str] = mapped_column(String(20), default="")
    language: Mapped[str] = mapped_column(String(4), default="")
    read_back_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SmsMessage(Base):
    __tablename__ = "sms_outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    to_enc: Mapped[str] = mapped_column(Text)
    to_masked: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(Text)
    purpose: Mapped[str] = mapped_column(String(30))
    subject_hash: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(10), default="queued")  # queued | sent | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    provider_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditLog(Base):
    """Append-only, hash-chained. details must never contain personal data."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor_role: Mapped[str] = mapped_column(String(20), default="system")
    action: Mapped[str] = mapped_column(String(40), index=True)
    entity: Mapped[str] = mapped_column(String(30), default="")
    entity_ref: Mapped[str] = mapped_column(String(40), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64), default="")
    hash: Mapped[str] = mapped_column(String(64), default="")


class InviteCode(Base):
    """Single-use, time-limited PHC invite code bound to a specific role and PHC."""

    __tablename__ = "invite_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    code_hint: Mapped[str] = mapped_column(String(12))
    role: Mapped[str] = mapped_column(String(20), default="asha")
    phc_id: Mapped[int] = mapped_column(ForeignKey("phcs.id"), index=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    used_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WebAuthnCredential(Base):
    """Registered platform biometric passkey credential (FIDO2/WebAuthn public key only)."""

    __tablename__ = "webauthn_credentials"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    credential_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    public_key_spki_b64: Mapped[str] = mapped_column(Text)
    alg: Mapped[int] = mapped_column(Integer, default=-7)  # -7 ES256, -257 RS256
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    device_label: Mapped[str] = mapped_column(String(80), default="This device")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PushSubscription(Base):
    """W3C Web Push subscription for background alerts when the PWA tab is closed."""

    __tablename__ = "push_subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    phc_id: Mapped[int | None] = mapped_column(ForeignKey("phcs.id", ondelete="SET NULL"), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(20), index=True)
    endpoint: Mapped[str] = mapped_column(Text)
    endpoint_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    p256dh: Mapped[str] = mapped_column(String(255))
    auth: Mapped[str] = mapped_column(String(128))
    user_agent: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SyncLog(Base):
    """De-identified offline sync batch diagnostics (never stores patient names/readings)."""

    __tablename__ = "sync_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    total_ops: Mapped[int] = mapped_column(Integer, default=0)
    ok_ops: Mapped[int] = mapped_column(Integer, default=0)
    dup_ops: Mapped[int] = mapped_column(Integer, default=0)
    failed_ops: Mapped[int] = mapped_column(Integer, default=0)
    first_error: Mapped[str | None] = mapped_column(String(120), nullable=True)



