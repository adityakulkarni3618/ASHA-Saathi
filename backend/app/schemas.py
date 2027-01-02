from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


class ConsentIn(BaseModel):
    given: bool
    method: Literal["spoken", "assisted"] = "spoken"
    language: Literal["mr", "hi", "en"] = "mr"
    read_back_confirmed: bool = False
    given_at: str | None = None


class BirthPlanIn(BaseModel):
    facility: str = Field(default="", max_length=120)
    transport_ready: bool = False
    blood_donor: bool = False
    mcp_card_ready: bool = False


class WomanOp(BaseModel):
    op: Literal["create_woman"]
    client_uuid: str = Field(min_length=8, max_length=64)
    code: str = Field(default="", max_length=16)
    display_name: str = Field(max_length=80)
    age: int
    village_id: int | None = None
    phone: str | None = Field(default=None, max_length=20)
    family_phone: str | None = Field(default=None, max_length=20)
    abha_ref: str | None = Field(default=None, max_length=40)
    gravida: int | None = Field(default=None, ge=1, le=20)
    high_risk_history: bool = False
    blood_group: Literal["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"] | None = None
    td_status: Literal["none", "td1", "td2", "booster"] | None = None
    ifa_tablets: int | None = Field(default=None, ge=0, le=500)
    edd_date: str | None = None
    birth_plan: BirthPlanIn | None = None
    consent: ConsentIn


class VisitOp(BaseModel):
    op: Literal["create_visit"]
    client_uuid: str = Field(min_length=8, max_length=64)
    woman_code: str = Field(max_length=16)
    visit_date: str | None = None
    captured_at: str | None = None
    visit_type: Literal["anc", "pnc"] = "anc"
    postpartum_days: int | None = None
    weeks: int | None = None
    bp_sys: int | None = None
    bp_dia: int | None = None
    hb: float | None = None
    temp_c: float | None = None
    pulse: int | None = None
    spo2: int | None = None
    urine_protein: Literal["nil", "trace", "+1", "+2"] | None = None
    baby_temp_c: float | None = None
    baby_resp_rate: int | None = None
    kmc_started: bool = False
    jaundice_seen: bool = False
    baby_weight_kg: float | None = Field(default=None, ge=0.4, le=12.0)
    immunisations_given: list[Literal["opv1", "penta1", "rota1", "ipv1", "opv2", "penta2", "measles1"]] = Field(default_factory=list, max_length=7)
    attachment_b64: str | None = Field(default=None, max_length=220000)
    symptoms: list[str] = Field(default_factory=list, max_length=20)
    ifa_given: int | None = Field(default=None, ge=0, le=360)
    td_dose: Literal["td1", "td2", "booster"] | None = None
    calcium_given: bool = False
    birth_doses_given: list[Literal["bcg", "opv0", "hepb"]] = Field(default_factory=list, max_length=5)
    notes: str = Field(default="", max_length=500)
    entered_via: Literal["app", "voice", "sms", "ivr", "whatsapp"] = "app"
    readback_confirmed: bool = True
    assisted: bool = False


class BirthPlanOp(BaseModel):
    op: Literal["update_birth_plan"]
    client_uuid: str = Field(min_length=8, max_length=64)
    woman_code: str = Field(max_length=16)
    edd_date: str | None = None
    birth_plan: BirthPlanIn


class MissedVisitOp(BaseModel):
    op: Literal["log_missed_visit"]
    client_uuid: str = Field(min_length=8, max_length=64)
    woman_code: str = Field(max_length=16)
    missed_reason: Literal["maika", "hospitalized", "refused", "unavailable"]
    next_visit_due: str | None = None


class WithdrawOp(BaseModel):
    op: Literal["withdraw_consent"]
    client_uuid: str = Field(min_length=8, max_length=64)
    woman_code: str = Field(max_length=16)
    via: Literal["asha", "app"] = "asha"


class DeliveryOp(BaseModel):
    op: Literal["record_delivery"]
    client_uuid: str = Field(min_length=8, max_length=64)
    woman_code: str = Field(max_length=16)
    delivery_date: str | None = None
    delivery_outcome: Literal["live_birth", "stillbirth", "miscarriage"] = "live_birth"
    birth_weight_kg: float | None = Field(default=None, ge=0.4, le=6.5)


Op = Annotated[Union[WomanOp, VisitOp, DeliveryOp, BirthPlanOp, MissedVisitOp, WithdrawOp], Field(discriminator="op")]


class SyncIn(BaseModel):
    ops: list[Op] = Field(max_length=200)


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=500)


class OutcomeIn(BaseModel):
    outcome: Literal["arrived", "treated_phc", "referred_fru", "delivered", "lost_to_followup"]
    note: str = Field(default="", max_length=500)


class VoiceParseIn(BaseModel):
    transcript: str = Field(max_length=1000)
    lang: Literal["mr", "hi", "en"] = "mr"


class SmsInboundIn(BaseModel):
    sender: str = Field(alias="from", max_length=20)
    text: str = Field(max_length=300)

    model_config = {"populate_by_name": True}


class UserCreateIn(BaseModel):
    username: str = Field(min_length=3, max_length=60)
    password: str = Field(min_length=8, max_length=200)
    full_name: str = Field(min_length=2, max_length=120)
    role: Literal["asha", "officer", "admin", "fru_staff"]
    phc_id: int | None = None
    phone: str | None = Field(default=None, max_length=20)
    language: Literal["mr", "hi", "en"] = "mr"


class UserPatchIn(BaseModel):
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)
    language: Literal["mr", "hi", "en"] | None = None


class VillageCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phc_id: int


class PhcCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    block: str = Field(default="", max_length=80)
    district: str = Field(default="", max_length=80)
    coordinator_name: str = Field(default="", max_length=120)
    coordinator_phone: str | None = Field(default=None, max_length=20)
    sla_minutes: int | None = Field(default=None, ge=5, le=240)
    phc_phone: str = Field(default="", max_length=24)
    fru_name: str = Field(default="", max_length=120)
    fru_phone: str = Field(default="", max_length=24)
    working_hours: str = Field(default="24x7 Labor Room · OPD 09:00–17:00", max_length=120)
    blood_bank: bool = False
    duty_status: Literal["on_duty", "away_fru"] = "on_duty"
    duty_note: str = Field(default="", max_length=200)
    custom_advice: list[str] = Field(default_factory=list, max_length=10)


class PhcPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    block: str | None = Field(default=None, max_length=80)
    district: str | None = Field(default=None, max_length=80)
    coordinator_name: str | None = Field(default=None, max_length=120)
    coordinator_phone: str | None = Field(default=None, max_length=20)
    sla_minutes: int | None = Field(default=None, ge=5, le=240)
    phc_phone: str | None = Field(default=None, max_length=24)
    fru_name: str | None = Field(default=None, max_length=120)
    fru_phone: str | None = Field(default=None, max_length=24)
    working_hours: str | None = Field(default=None, max_length=120)
    blood_bank: bool | None = None
    duty_status: Literal["on_duty", "away_fru"] | None = None
    duty_note: str | None = Field(default=None, max_length=200)
    custom_advice: list[str] | None = Field(default=None, max_length=10)


class PhcDutyIn(BaseModel):
    duty_status: Literal["on_duty", "away_fru"]
    duty_note: str = Field(default="", max_length=200)
    phc_id: int | None = None


class IvrInboundIn(BaseModel):
    caller: str = Field(alias="from", max_length=20)
    call_sid: str = Field(default="", max_length=64)
    action: Literal["welcome", "screen", "status", "withdraw"] = "welcome"
    code: str = Field(default="", max_length=16)
    digits: str = Field(default="", max_length=20)
    confirm: str = Field(default="", max_length=4)
    lang: str = Field(default="", max_length=4)
    bp_sys: int | None = None
    bp_dia: int | None = None
    hb: float | None = None
    weeks: int | None = None
    visit_type: Literal["anc", "pnc"] = "anc"
    postpartum_days: int | None = None

    model_config = {"populate_by_name": True}


class PublicWithdrawIn(BaseModel):
    code: str = Field(min_length=4, max_length=16)
    phone: str = Field(min_length=10, max_length=20)


class AmbulanceTapIn(BaseModel):
    woman_code: str = Field(min_length=4, max_length=16)
    visit_uuid: str | None = Field(default=None, max_length=64)


class ProfilePatchIn(BaseModel):
    language: Literal["mr", "hi", "en"]


class InviteCreateIn(BaseModel):
    role: Literal["asha", "officer", "fru_staff"] = "asha"
    phc_id: int
    expires_days: int = Field(default=7, ge=1, le=90)


class InviteActivateIn(BaseModel):
    invite_code: str = Field(min_length=4, max_length=32)
    username: str = Field(min_length=3, max_length=60)
    password: str = Field(min_length=8, max_length=200)
    full_name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=20)
    language: Literal["mr", "hi", "en"] = "mr"


class WebAuthnRegisterVerifyIn(BaseModel):
    challenge_token: str = Field(min_length=16, max_length=1000)
    credential_id: str = Field(min_length=12, max_length=255)
    client_data_json: str = Field(min_length=16, max_length=4000)
    public_key_spki_b64: str = Field(min_length=24, max_length=2000)
    alg: Literal[-7, -257] = -7
    device_label: str = Field(default="This device", max_length=80)


class WebAuthnLoginOptionsIn(BaseModel):
    username: str | None = Field(default=None, max_length=60)
    credential_id: str | None = Field(default=None, max_length=255)


class WebAuthnLoginVerifyIn(BaseModel):
    challenge_token: str = Field(min_length=16, max_length=1000)
    credential_id: str = Field(min_length=12, max_length=255)
    client_data_json: str = Field(min_length=16, max_length=4000)
    authenticator_data: str = Field(min_length=32, max_length=2000)
    signature: str = Field(min_length=16, max_length=2000)


class PushKeysIn(BaseModel):
    p256dh: str = Field(min_length=20, max_length=255)
    auth: str = Field(min_length=8, max_length=128)


class PushSubscribeIn(BaseModel):
    endpoint: str = Field(min_length=12, max_length=2000)
    keys: PushKeysIn


class PushUnsubscribeIn(BaseModel):
    endpoint: str = Field(min_length=12, max_length=2000)


class TransportIn(BaseModel):
    transport_status: Literal["requested", "assigned", "en_route", "arrived"]
    ambulance_ref: str = Field(default="", max_length=80)


class ReassignIn(BaseModel):
    from_asha_id: int
    to_asha_id: int
    village_id: int | None = None
    woman_codes: list[str] = Field(default_factory=list, max_length=200)


class WhatsAppInboundIn(BaseModel):
    sender: str = Field(alias="from", max_length=32)
    text: str = Field(max_length=400)

    model_config = {"populate_by_name": True}


class TeleconsultIn(BaseModel):
    teleconsult_url: str | None = Field(default=None, max_length=255)


class FruCheckinIn(BaseModel):
    outcome: Literal["arrived", "treated_phc", "referred_fru", "delivered"] = "arrived"
    note: str = Field(default="", max_length=300)



