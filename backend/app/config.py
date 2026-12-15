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
    # 응답 한 번의 출력 토큰 상한(추론 토큰 포함)과 요청 시간 제한. Raon이 같은 말을 반복하며 13만 토큰을
    # 만들어 9분 넘게 걸린 적이 있어서 둔다. 처음엔 2048이었는데, Agent의 주간 리포트에서 보이지 않는 추론만
    # 1,400~2,048토큰을 써 답이 비거나 잘려서 4096으로 올렸다.
    chat_max_tokens: int = 4096
    chat_timeout_seconds: float = 60

    embedding_provider: str = "google_genai"
    embedding_model: str = "gemini-embedding-2"
    embedding_api_key: str | None = None
    embedding_base_url: str | None = None
    # 벡터 차원. chunks.embedding 컬럼의 vector(N)과 같아야 한다. 바꾸면 전부 재색인해야 한다.
    embedding_dimensions: int = 768

    # RAG: 1등 chunk의 cosine 유사도가 이 값보다 낮으면 LLM을 부르지 않고 "근거 부족"으로 답한다.
    # chunking 실험에서 관련 있는 질문은 최소 0.626, 관련 없는 질문은 최대 0.602였다(gemini-embedding-2, 768차원).
    # embedding 모델이나 작업 지시 prefix를 바꾸면 분포가 달라지므로 다시 재야 한다.
    rag_min_similarity: float = 0.60
    # Agent 최종 답변의 추론 강도. 모은 tool 결과를 정리하는 일이라 깊은 추론이 필요 없다. Raon(추론 모델)은
    # 기본 강도에서 보이지 않는 추론에 600~4,096토큰을 써 답이 비거나 잘렸고, "low"에서는 300~600토큰, 2~3초였다.
    # OpenAI 호환 제공자(CHAT_PROVIDER=openai)에만 넘긴다. 비우면 넘기지 않는다.
    agent_final_reasoning_effort: str | None = "low"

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
