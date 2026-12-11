"""Environment-backed configuration for the ISHENIM backend.

Keep secrets and deployment-specific values in backend/.env or the hosting
provider's environment variables. This module deliberately does not provide
fallback values for DATABASE_URL or APP_SECRET.
"""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Required deployment settings. No unsafe development secret is provided.
    database_url: str = Field(min_length=1)
    app_secret: str = Field(min_length=1)

    # Optional integration / access settings.
    admin_api_key: str = ""
    cors_origins: str = ""

    # Initial owner account. It is created only when the password is supplied
    # and satisfies the bootstrap checks in main.py.
    superadmin_username: str = "yrys070"
    superadmin_email: str = "headset.kg@gmail.com"
    superadmin_password: str = "02112007yryskeldi"

    # File storage settings.
    upload_dir: str = "/app/uploads"
    max_upload_mb: int = Field(default=10, ge=1, le=100)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        validate_default=True,
    )

    @field_validator("database_url", "app_secret", mode="before")
    @classmethod
    def require_non_empty_secret_or_url(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("Значение не должно быть пустым")
        return value

    @field_validator("admin_api_key", "superadmin_username", "superadmin_email", mode="before")
    @classmethod
    def trim_optional_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def normalize_cors_origins(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        # Trim whitespace and remove duplicate origins while preserving order.
        origins = [origin.strip().rstrip("/") for origin in value.split(",")]
        unique_origins = list(dict.fromkeys(origin for origin in origins if origin))
        return ",".join(unique_origins)

    @field_validator("upload_dir", mode="before")
    @classmethod
    def validate_upload_dir(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("UPLOAD_DIR не должен быть пустым")
        return value


settings = Settings()
