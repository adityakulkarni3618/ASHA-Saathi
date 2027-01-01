import os
from functools import lru_cache

from pydantic import BaseModel

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict  # type: ignore
    _HAS_PYDANTIC_SETTINGS = True
except ImportError:  # pragma: no cover - fallback when only pydantic + python-dotenv are installed
    _HAS_PYDANTIC_SETTINGS = False
    BaseSettings = BaseModel  # type: ignore

DEFAULT_SECRET = "change-me-in-production-please-use-32+chars"
DEFAULT_SMS_SECRET = "dev-sms-secret"


class Settings(BaseSettings):
    if _HAS_PYDANTIC_SETTINGS:
        model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "ASHA Saathi"
    environment: str = "development"  # development | production
    database_url: str = "sqlite:///./asha_saathi.db"
    secret_key: str = DEFAULT_SECRET
    auto_migrate: bool = False  # run alembic upgrade head on startup when true

    # ASHAs work offline for days, so their tokens live longer than officer tokens.
    token_minutes_asha: int = 60 * 24 * 3
    token_minutes_officer: int = 60 * 12

    # Officer response window before the case escalates.
    sla_minutes: int = 30
    sla_check_seconds: int = 60
    run_background_worker: bool = True

    # Rate limiting (optional Redis for multi-worker deployments; falls back to in-memory)
    redis_url: str = ""

    # Web Push (VAPID): optional explicit keys; derived deterministically from SECRET_KEY when blank
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:alerts@asha-saathi.local"

    # SMS Gateway (mock | msg91 | twilio | webhook)
    sms_provider: str = "mock"
    sms_webhook_secret: str = DEFAULT_SMS_SECRET
    sms_gateway_url: str = ""
    sms_gateway_token: str = ""
    msg91_auth_key: str = ""
    msg91_sender_id: str = "ASHASA"
    msg91_template_id: str = ""
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""

    # PHC Referral Integration (mock | fhir_webhook)
    phc_provider: str = "mock"
    phc_fhir_url: str = ""
    phc_fhir_token: str = ""

    # WhatsApp Channel Adapter (mock | meta | webhook)
    whatsapp_provider: str = "mock"
    whatsapp_api_url: str = ""
    whatsapp_api_token: str = ""
    whatsapp_phone_id: str = ""

    # ABDM / ABHA Integration (mock | sandbox)
    abdm_provider: str = "mock"
    abdm_gateway_url: str = "https://dev.abdm.gov.in/gateway"
    abdm_client_id: str = ""
    abdm_client_secret: str = ""

    # Optional second-opinion model (trained by ml/train_model.py). It can only raise concern.
    risk_model_path: str = "ml/model.joblib"
    teleconsult_base_url: str = "https://meet.jit.si"

    seed_on_start: bool = False
    cors_origins: str = ""  # comma separated; empty = same-origin only
    frontend_dir: str = "../frontend"

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def sqlalchemy_database_url(self) -> str:
        url = (self.database_url or "").strip()
        if url.startswith("postgres://"):
            return "postgresql://" + url[len("postgres://"):]
        return url


def _load_fallback() -> Settings:
    values: dict[str, object] = {}
    try:
        from dotenv import dotenv_values
        if os.path.exists(".env"):
            for k, v in dotenv_values(".env").items():
                if v is not None:
                    values[k.lower()] = v
    except ImportError:
        pass
    for field_name in Settings.model_fields:
        env_val = os.environ.get(field_name.upper())
        if env_val is not None:
            values[field_name] = env_val
    return Settings(**values)


@lru_cache
def get_settings() -> Settings:
    return Settings() if _HAS_PYDANTIC_SETTINGS else _load_fallback()
