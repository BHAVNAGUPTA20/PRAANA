"""Environment-based configuration. No secrets are hard-coded: values come from environment
variables or a local .env file (see infra/.env.example)."""
from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="PRAANA_", extra="ignore")

    env: str = "development"  # development | test | production
    database_url: str = "postgresql+psycopg://praana:praana_dev@localhost:5432/praana"
    jwt_secret: str = "CHANGE_ME_IN_ENV"  # must be overridden outside development
    jwt_algorithm: str = "HS256"
    patient_token_minutes: int = 60 * 24
    staff_token_minutes: int = 15  # idle timeout per Blueprint §X.5 (local policy may change)
    otp_ttl_seconds: int = 300
    otp_max_attempts: int = 5
    sms_provider: str = "console"  # console | <vendor adapter name>
    ivr_provider: str = "console"
    cors_origins: str = "http://localhost:3000"
    escalation_loop_seconds: int = 30
    service_hours_text: str = "Messages are reviewed 8 am – 8 pm, Monday to Saturday (DEMO VALUE – set by institution)."
    emergency_number: str = "112"
    hospital_emergency_phone: str = "[set hospital emergency number]"
    # Public demonstration deployments that hold ONLY synthetic data may set PRAANA_DEMO_MODE=true.
    # It shows OTP codes and TOTP helpers for synthetic accounts only; production safeguards stay on.
    demo_mode: bool = False

    @field_validator("database_url")
    @classmethod
    def _normalise_db_url(cls, v: str) -> str:
        # Neon/Render/Heroku give postgres:// or postgresql://; pin the installed psycopg 3 driver.
        v = v.strip()
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def is_dev(self) -> bool:
        return self.env in ("development", "test")

    @property
    def demo_helpers(self) -> bool:
        """Development helpers (OTP shown on screen, TOTP helper) – synthetic accounts only outside development."""
        return self.is_dev or self.demo_mode


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.env == "production" and (s.jwt_secret == "CHANGE_ME_IN_ENV" or len(s.jwt_secret) < 32):
        raise RuntimeError("PRAANA_JWT_SECRET must be set (32+ characters) in production")
    if s.env == "production" and "praana_dev" in s.database_url:
        raise RuntimeError("Development database credentials must not be used in production")
    return s
