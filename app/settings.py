from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    APP_VERSION: str = "0.3.0-dev"
    ENVIRONMENT: str = "development"

    LLM_PROVIDER: Literal["mock", "real", "recorded"] = "mock"
    RECORD_MODE: Literal["replay", "record", "passthrough"] = "replay"
    LLM_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    LLM_MODEL: str = "gemini-1.5-flash"
    LLM_API_KEY: str = ""
    LLM_TIMEOUT_S: float = 10.0

    MOCK_DELAY_MS: int = 0
    MOCK_FAILURE_RATE: float = 0.0
    MOCK_FAILURE_KIND: str = "none"

    BUDGET_DAILY_USD: float = 1.0

    DB_PATH: str = "app_database.db"

    @property
    def app_version(self) -> str:
        return self.APP_VERSION

    @property
    def llm_provider(self) -> str:
        return self.LLM_PROVIDER

    @property
    def llm_model(self) -> str:
        return self.LLM_MODEL

    @property
    def db_path(self) -> str:
        return self.DB_PATH

    def validate_setup(self) -> None:
        pass

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

settings = Settings()