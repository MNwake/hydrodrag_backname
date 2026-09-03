from typing import List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.config.app_release_config import AppReleaseConfig, MobileReleaseConfig


class Settings(BaseSettings):
    api_base_url: str = Field(min_length=1)
    database_url: str = Field(min_length=1)
    cors_origins: List[str] = []
    debug: bool = False
    log_level: Optional[str] = Field(
        default=None,
        description="Override log level (DEBUG, INFO, WARNING, ERROR). Defaults from DEBUG flag.",
    )

    smtp_host: str = Field(min_length=1)
    smtp_port: int
    smtp_username: str = Field(min_length=1)
    smtp_password: str = Field(min_length=1)
    smtp_from_email: str = Field(min_length=1)

    jwt_secret: str = Field(min_length=1)
    jwt_algorithm: str = "HS256"
    jwt_access_token_minutes: int = 60

    admin_api_key: str = Field(min_length=1)

    paypal_base_url: str = Field(min_length=1)
    paypal_client_id: str = Field(min_length=1)
    paypal_secret: str = Field(min_length=1)
    paypal_webhook_id: str | None = None
    payment_checkout_expiry_minutes: int = 30
    paypal_checkout_abandon_timeout_minutes: int = 60
    mobile_paypal_return_url: str = "com.koesterventures.hydrodrags://paypalpay"

    server_version: str = "2.4.1"
    mobile_latest_version: str = "1.4.0"
    mobile_minimum_version: str = "1.4.0"
    mobile_ios_store_url: str = (
        "https://apps.apple.com/us/app/hydrodrags/id6759012656"
    )
    mobile_android_store_url: str = (
        "https://play.google.com/store/apps/details"
        "?id=com.koesterventures.hydrodrags"
    )
    mobile_update_message: str | None = (
        "Update available with improved event registration and bug fixes."
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    def effective_log_level(self) -> str:
        if self.log_level:
            return self.log_level.upper()
        return "DEBUG" if self.debug else "INFO"

    @property
    def app_release_config(self) -> AppReleaseConfig:
        return AppReleaseConfig(
            server_version=self.server_version,
            mobile=MobileReleaseConfig(
                latest=self.mobile_latest_version,
                minimum=self.mobile_minimum_version,
                ios_store=self.mobile_ios_store_url,
                android_store=self.mobile_android_store_url,
                message=self.mobile_update_message,
            ),
        )
