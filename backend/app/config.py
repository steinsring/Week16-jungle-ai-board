from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://board:board@localhost:5433/board"

    # "제공자:모델" 형식. 예: google_genai:gemini-flash-latest, openai:gpt-…, anthropic:claude-…
    chat_model: str = "google_genai:gemini-flash-latest"
    chat_api_key: str | None = None
    chat_base_url: str | None = None

    embedding_model: str = "google_genai:gemini-embedding-001"
    embedding_api_key: str | None = None
    embedding_base_url: str | None = None


settings = Settings()
