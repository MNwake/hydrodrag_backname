from typing import Any

from pydantic import BaseModel, ConfigDict

from core.config.app_release_config import MobileReleaseConfig


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: str
    database: dict[str, Any]
    server_version: str
    mobile: MobileReleaseConfig
