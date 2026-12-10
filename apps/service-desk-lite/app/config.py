"""Runtime settings, read from environment variables (12-factor style)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    database_url: str = "sqlite:///./service-desk.db"
    # Write access to service status + banner. Injected from a (Sealed) Secret.
    admin_token: str = "CHANGE_ME"
    # Optional banner text forced by the environment (e.g. a maintenance window).
    default_banner: str = ""
    seed_file: str = "data/seed-services.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
