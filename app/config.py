"""Application settings, read from the environment or an optional `.env`.

Every variable takes the `OFFERTRAIL_` prefix, so `OFFERTRAIL_OLLAMA_MODEL=phi3`
overrides the model. Defaults are chosen so a fresh clone runs with no
configuration at all.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OFFERTRAIL_", env_file=".env")

    # Relative to the working directory the app is started from.
    database_url: str = "sqlite:///./offertrail.db"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_timeout_seconds: float = 120.0

    # Days without activity before an application counts as stale.
    stale_after_days: int = 14

    # Overrides the profile.toml / profile.example.toml lookup.
    profile_path: str | None = None

    # Daily scout schedule, run in-process by the app.
    scout_enabled: bool = True
    scout_hour: int = 6
    scout_minute: int = 30
    # Run a missed scout on startup if the machine was asleep at the scheduled
    # time. Without this, closing the laptop overnight means no morning jobs.
    scout_catch_up: bool = True

    # Backups taken before each scheduled scout, oldest pruned beyond this.
    backup_keep: int = 14


@lru_cache
def get_settings() -> Settings:
    return Settings()
