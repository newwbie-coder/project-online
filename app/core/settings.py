from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Per-deployment configuration. One process = one business instance."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    instance_id: str = Field(default="bunty-toys", alias="INSTANCE_ID")
    business_name: str = Field(default="Bunty Toys", alias="BUSINESS_NAME")
    database_url: str = Field(
        default="sqlite+pysqlite:///./data/dev.db",
        alias="DATABASE_URL",
    )

    tally_host: str = Field(default="localhost", alias="TALLY_HOST")
    tally_port: int = Field(default=9000, alias="TALLY_PORT")
    tally_company: str = Field(default="", alias="TALLY_COMPANY")
    tally_use_https: bool = Field(default=False, alias="TALLY_USE_HTTPS")
    tally_timeout_ms: int = Field(default=60_000, alias="TALLY_TIMEOUT_MS")

    wc_base_url: str = Field(default="", alias="WC_BASE_URL")
    wc_consumer_key: str = Field(default="", alias="WC_CONSUMER_KEY")
    wc_consumer_secret: str = Field(default="", alias="WC_CONSUMER_SECRET")
    wc_webhook_secret: str = Field(default="", alias="WC_WEBHOOK_SECRET")

    # WordPress application password — only needed to upload photos to the site
    wp_username: str = Field(default="", alias="WP_USERNAME")
    wp_app_password: str = Field(default="", alias="WP_APP_PASSWORD")

    image_root: str = Field(default="./data/images", alias="IMAGE_ROOT")
    secret_key: str = Field(default="dev-insecure-change-me", alias="SECRET_KEY")
    admin_username: str = Field(default="admin", alias="ADMIN_USERNAME")
    admin_password: str = Field(default="admin", alias="ADMIN_PASSWORD")

    enable_quicksell_migration: bool = Field(default=False, alias="ENABLE_QUICKSELL_MIGRATION")
    enable_bulk_image_import: bool = Field(default=False, alias="ENABLE_BULK_IMAGE_IMPORT")
    confirmation_mode: Literal["staff", "direct"] = Field(default="staff", alias="CONFIRMATION_MODE")

    sync_schedule_minutes: int = Field(default=30, alias="SYNC_SCHEDULE_MINUTES")
    job_poll_seconds: int = Field(default=5, alias="JOB_POLL_SECONDS")
    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8080, alias="API_PORT")

    # Default Tally accounting mappings (overridable via instance_settings table)
    default_price_level: str = Field(default="CASH SALES", alias="DEFAULT_PRICE_LEVEL")
    default_sales_voucher_type: str = Field(default="Sales", alias="DEFAULT_SALES_VOUCHER_TYPE")
    default_sales_ledger: str = Field(default="Sales", alias="DEFAULT_SALES_LEDGER")

    @field_validator("instance_id")
    @classmethod
    def normalize_instance_id(cls, v: str) -> str:
        slug = v.strip().lower().replace(" ", "-")
        if not slug:
            raise ValueError("INSTANCE_ID is required")
        return slug

    @property
    def tally_company_or_none(self) -> str | None:
        name = self.tally_company.strip()
        return name or None

    @property
    def wc_configured(self) -> bool:
        return bool(
            self.wc_base_url.strip()
            and self.wc_consumer_key.strip()
            and self.wc_consumer_secret.strip()
        )

    @property
    def wp_media_configured(self) -> bool:
        return bool(self.wp_username.strip() and self.wp_app_password.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()
