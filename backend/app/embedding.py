"""embedding 입력 형식과 API 호출.

gemini-embedding-2는 task_type 인자 대신 입력 앞에 작업 지시를 붙인다. 문서와 질문의 형식이 짝을 이뤄야
검색이 잘 되므로, 형식은 이 파일에서만 만든다(색인은 document_input, 검색은 query_input).
"""

import sys
import time

from langchain_core.embeddings import Embeddings

from app.llm import get_embeddings

BATCH_SIZE = 20  # 한 번에 보내는 텍스트 수. 무료 등급은 텍스트 하나가 요청 하나로 계산된다
RATE_LIMIT_WAIT_SECONDS = 65  # 분당 한도(429)는 1분 지나면 풀린다
MAX_RETRIES = 3


class DailyQuotaExceeded(RuntimeError):
    """하루 한도(무료 등급은 모델마다 1000건)를 다 썼다. 기다려도 오늘은 풀리지 않는다."""


def document_input(text: str) -> str:
    # chunk에는 제목이 본문 안에 들어 있어서(첫 chunk만) title 칸은 비워 둔다. 실험 S6과 같은 형식이다.
    return f"title: none | text: {text}"


def query_input(question: str) -> str:
    return f"task: question answering | query: {question}"


def embed_documents(texts: list[str], embeddings: Embeddings | None = None) -> list[list[float]]:
    """chunk 원문들을 embedding한다. 작업 지시는 여기서 붙인다."""
    model = embeddings or get_embeddings()
    inputs = [document_input(t) for t in texts]
    vectors: list[list[float]] = []
    for start in range(0, len(inputs), BATCH_SIZE):
        vectors += _with_retry(lambda batch=inputs[start : start + BATCH_SIZE]: model.embed_documents(batch))
    return vectors


def embed_query(question: str, embeddings: Embeddings | None = None) -> list[float]:
    model = embeddings or get_embeddings()
    return _with_retry(lambda: model.embed_query(query_input(question)))


def _with_retry(call):
    for attempt in range(MAX_RETRIES + 1):
        try:
            return call()
        except Exception as e:
            message = str(e)
            if "PerDay" in message or "per day" in message:
                raise DailyQuotaExceeded(message[:300]) from e
            if "429" not in message and "RESOURCE_EXHAUSTED" not in message:
                raise
            if attempt == MAX_RETRIES:
                raise
            # stdout은 MCP stdio 서버의 통신 통로라 안내는 stderr로 쓴다
            print(f"embedding 분당 한도에 걸려 {RATE_LIMIT_WAIT_SECONDS}초 뒤 다시 시도합니다 ({attempt + 1}/{MAX_RETRIES})", file=sys.stderr)
            time.sleep(RATE_LIMIT_WAIT_SECONDS)
