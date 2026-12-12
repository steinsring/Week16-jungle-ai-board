import os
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
    embedding_model: str = "gemini-embedding-2"
    embedding_api_key: str | None = None
    embedding_base_url: str | None = None
    # 벡터 차원. chunks.embedding 컬럼의 vector(N)과 같아야 한다. 바꾸면 전부 재색인해야 한다.
    embedding_dimensions: int = 768

    # LangSmith 추적 (선택). 켜면 LLM 호출 내용이 LangSmith 서버로 전송된다.
    langsmith_tracing: bool = False
    langsmith_api_key: str | None = None
    langsmith_project: str = "krafton-jungle-ai-board"


def _export_langsmith_env(s: Settings) -> None:
    # LangSmith는 Settings가 아니라 프로세스 환경변수를 읽는다. 그래서 .env 값을 환경변수로 올려 준다.
    if not s.langsmith_tracing:
        return
    if not s.langsmith_api_key:
        print("LANGSMITH_TRACING=true지만 LANGSMITH_API_KEY가 비어 있어 추적을 켜지 않습니다.")
        return
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = s.langsmith_api_key
    os.environ["LANGSMITH_PROJECT"] = s.langsmith_project


settings = Settings()
_export_langsmith_env(settings)
