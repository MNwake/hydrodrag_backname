from pydantic import BaseModel, ConfigDict


class MobileReleaseConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    latest: str
    minimum: str
    ios_store: str
    android_store: str
    message: str | None = None


class AppReleaseConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    server_version: str
    mobile: MobileReleaseConfig
