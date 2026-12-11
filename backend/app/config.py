from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://board:board@localhost:5433/board"

    # provider는 LangChain 통합 이름(통신 방식)이다. 예: google_genai, openai, anthropic
    # OpenAI 호환 API(Raon 등)는 provider=openai에 base_url을 준다.
    chat_provider: str = "google_genai"
    chat_model: str = "gemini-flash-latest"
    chat_api_key: str | None = None
    chat_base_url: str | None = None

    embedding_provider: str = "google_genai"
    embedding_model: str = "gemini-embedding-001"
    embedding_api_key: str | None = None
    embedding_base_url: str | None = None


settings = Settings()
