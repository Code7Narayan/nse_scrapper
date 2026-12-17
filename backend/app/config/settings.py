"""
app/config/settings.py  — preserved from original with no breaking changes.
"""

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from typing import Optional
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: str = Field("production")
    app_host: str = Field("0.0.0.0")
    app_port: int = Field(8000)
    app_secret_key: str = Field(..., description="Secret key for signing tokens")
    debug: bool = Field(False)

    db_host: str = Field("localhost")
    db_port: int = Field(3306)
    db_name: str = Field(...)
    db_user: str = Field(...)
    db_password: str = Field(...)
    db_charset: str = Field("utf8mb4")
    db_pool_size: int = Field(10)
    db_max_overflow: int = Field(20)
    db_pool_recycle: int = Field(3600)

    ai_provider: str = Field("groq")

    # Groq provider settings (supports both groq_* and legacy grok_* aliases)
    groq_api_key: Optional[str] = Field(None)
    grok_api_key: Optional[str] = Field(None)
    groq_base_url: str = Field("https://api.groq.com/openai/v1")
    grok_base_url: str = Field("https://api.groq.com/openai/v1")
    groq_model: str = Field("qwen/qwen3.8-27b")
    grok_model: str = Field("qwen/qwen3.8-27b")
    groq_max_tokens: int = Field(2000)
    grok_max_tokens: int = Field(2000)
    groq_temperature: float = Field(0.7)
    grok_temperature: float = Field(0.7)

    # Google Gemini provider settings
    gemini_api_key: Optional[str] = Field(None)
    gemini_base_url: str = Field("https://generativelanguage.googleapis.com/v1beta/openai/")
    gemini_model: str = Field("gemini-3.8-flash")
    gemini_max_tokens: int = Field(2048)
    gemini_temperature: float = Field(0.7)

    # OpenAI (ChatGPT) provider settings — optional, used only when
    # ai_provider is set to 'openai'.
    openai_api_key: Optional[str] = Field(None)
    openai_base_url: str = Field("https://api.openai.com/v1")
    openai_model: str = Field("gpt-4o-mini")
    openai_max_tokens: int = Field(2000)
    openai_temperature: float = Field(0.7)

    @model_validator(mode="after")
    def sync_ai_keys(self) -> "Settings":
        if self.groq_api_key and not self.grok_api_key:
            self.grok_api_key = self.groq_api_key
        elif self.grok_api_key and not self.groq_api_key:
            self.groq_api_key = self.grok_api_key
        if self.grok_model and (not self.groq_model or self.groq_model == "openai/gpt-oss-20b"):
            self.groq_model = self.grok_model
        return self

    nse_base_url: str = Field("https://www.nseindia.com")
    nse_announcements_url: str = Field("https://www.nseindia.com/companies-listing/corporate-filings-announcements")
    nse_request_timeout: int = Field(30)
    nse_retry_attempts: int = Field(3)
    nse_retry_delay: int = Field(5)
    nse_user_agent: str = Field("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

    scheduler_enabled: bool = Field(True)
    scheduler_interval_minutes: int = Field(1)
    scheduler_start_time: str = Field("09:00")
    scheduler_end_time: str = Field("17:00")
    scheduler_timezone: str = Field("Asia/Kolkata")

    pdf_storage_path: str = Field("app/storage/pdfs")
    log_path: str = Field("app/logs")

    rate_limit_requests_per_minute: int = Field(60)

    default_news_status: str = Field("draft")
    default_news_category_id: int = Field(1)
    news_author_id: int = Field(1)

    @field_validator("pdf_storage_path", "log_path", mode="after")
    @classmethod
    def ensure_directories(cls, v: str) -> str:
        Path(v).mkdir(parents=True, exist_ok=True)
        return v

    @property
    def database_url(self) -> str:
        encoded_password = quote_plus(self.db_password)
        return (
            f"mysql+pymysql://{self.db_user}:{encoded_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
            f"?charset={self.db_charset}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
