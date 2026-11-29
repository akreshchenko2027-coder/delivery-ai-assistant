import os
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_version: str = "0.3.0-dev"
    environment: str = "development"

    # Вимикач АІ та версіонування
    ai_enabled: bool = Field(default=True)
    prompt_version: str = Field(default="v1.2")
    schema_version: str = Field(default="v1.0")

    # Основний і запасний провайдери
    llm_provider: str = Field(default="mock")
    llm_model: str = Field(default="gemini-1.5-flash")
    llm_api_key: str = Field(default="")
    llm_fallback_provider: str = Field(default="none")
    llm_fallback_model: str = Field(default="gemini-1.5-flash-8b")

    # Три види таймаутів + спільний дедлайн запиту
    llm_connect_timeout_s: float = Field(default=2.0)
    llm_attempt_timeout_s: float = Field(default=6.0)
    stream_idle_timeout_s: float = Field(default=3.0)
    request_deadline_s: float = Field(default=15.0)
    llm_timeout_s: float = Field(default=6.0)

    # Повтори, ліміти та бюджет
    llm_max_retries: int = Field(default=1)
    llm_retry_base_delay_s: float = Field(default=0.3)
    llm_max_concurrency: int = Field(default=3)
    llm_queue_timeout_s: float = Field(default=2.0)
    user_rate_limit_per_min: int = Field(default=15)
    daily_budget_usd: float = Field(default=1.00)

    # Запобіжник (Circuit Breaker)
    cb_failure_threshold: int = Field(default=3)
    cb_window_s: float = Field(default=60.0)
    cb_recovery_timeout_s: float = Field(default=30.0)

    # Кешування
    cache_enabled: bool = Field(default=True)
    cache_ttl_s: int = Field(default=600)
    cache_max_size: int = Field(default=256)

    # Навмисні збої для тестування (підставний провайдер і компонент)
    mock_delay_ms: int = Field(default=0)
    mock_failure_rate: float = Field(default=0.0)
    mock_failure_kind: str = Field(default="none")
    geo_failure_kind: str = Field(default="none")

    # Сховище та журнал
    db_path: str = Field(default="app_database.db")
    log_dir: str = Field(default="logs")
    log_file: str = Field(default="app.jsonl")
    log_max_bytes: int = Field(default=1_048_576)
    log_backup_count: int = Field(default=3)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    def validate_setup(self):
        valid_providers = ["mock", "gemini"]
        if self.llm_provider not in valid_providers:
            raise ValueError(
                f"Помилка конфігурації: Невідомий LLM_PROVIDER '{self.llm_provider}'. Допустимі: {valid_providers}"
            )
        if self.llm_provider != "mock" and not self.llm_api_key:
            raise ValueError("Помилка конфігурації: LLM_API_KEY є обов'язковим, коли LLM_PROVIDER != 'mock'")


settings = Settings()
