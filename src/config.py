"""Configuration settings for the backend service."""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.db.url import normalize_database_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Validation errors reach the logs, so they must not contain secrets.
        hide_input_in_errors=True,
    )

    API_TITLE: str = "Assenzo API"
    API_VERSION: str = "0.1.0"

    DATABASE_URL: str
    JWT_SECRET: str = Field(min_length=32)
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_HOURS: int = 24

    # Any OpenAI-compatible provider works; see the README for tested base URLs.
    AI_BASE_URL: str = "https://api.groq.com/openai/v1"
    AI_API_KEY: str = ""
    AI_MODEL: str = "openai/gpt-oss-20b"
    AI_TIMEOUT_MS: int = Field(default=60_000, gt=0)
    # Leave empty for models that reject the reasoning_effort parameter.
    AI_REASONING_EFFORT: str = "low"

    # Gemini embeddings let teachers add sources. Vectors from different models do
    # not mix, so changing the model means adding every source again.
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_MODEL: str = "gemini-embedding-2"

    # Extra time allowed after the deadline for the final submit to arrive.
    SUBMIT_GRACE_SECONDS: int = Field(default=30, ge=0)

    CORS_ORIGINS: list[str] = ["http://localhost:3000"]
    LOG_LEVEL: str = "INFO"

    @field_validator("CORS_ORIGINS")
    @classmethod
    def validate_cors_origins(cls, origins: list[str]) -> list[str]:
        if "*" in origins:
            raise ValueError("CORS_ORIGINS must contain explicit origins, not '*'")
        return origins

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def use_psycopg_driver(cls, database_url: str) -> str:
        return normalize_database_url(database_url)


settings = Settings()
