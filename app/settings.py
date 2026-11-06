import os
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_version: str = "0.2.0-dev"
    environment: str = "development"
    
    llm_provider: str = Field(default="mock")
    llm_model: str = Field(default="gemini-1.5-flash")
    llm_api_key: str = Field(default="")
    llm_timeout_s: float = 10.0
    
    mock_delay_ms: int = 0
    mock_failure_rate: float = 0.0
    mock_failure_kind: str = "none"
    
    db_path: str = "app_database.db"
    
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    def validate_setup(self):
        valid_providers = ["mock", "gemini"]
        if self.llm_provider not in valid_providers:
            raise ValueError(f"Помилка конфігурації: Невідомий LLM_PROVIDER '{self.llm_provider}'. Допустимі: {valid_providers}")
        if self.llm_provider != "mock" and not self.llm_api_key:
            raise ValueError("Помилка конфігурації: LLM_API_KEY є обов'язковим, коли LLM_PROVIDER != 'mock'")

settings = Settings()
