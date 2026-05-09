from typing import List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    def effective_log_level(self) -> str:
        if self.log_level:
            return self.log_level.upper()
        return "DEBUG" if self.debug else "INFO"
