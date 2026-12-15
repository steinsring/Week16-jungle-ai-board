"""채팅 모델과 embedding 모델을 만드는 단 하나의 장소.

제공자와 모델은 .env의 CHAT_PROVIDER/CHAT_MODEL, EMBEDDING_PROVIDER/EMBEDDING_MODEL로 고른다.
나머지 코드는 get_chat_model(), get_embeddings()만 부른다.
"""

from functools import lru_cache
from typing import Any

from langchain.chat_models import init_chat_model
from langchain.embeddings import init_embeddings
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel

from app.config import settings


def _client_kwargs(api_key: str | None, base_url: str | None) -> dict[str, Any]:
    # 값이 비어 있으면 넘기지 않는다. 그러면 각 제공자의 기본 환경변수(GOOGLE_API_KEY 등)를 쓴다.
    kwargs: dict[str, Any] = {}
    if api_key:
        kwargs["api_key"] = api_key
    if base_url:
        kwargs["base_url"] = base_url
    return kwargs


@lru_cache
def get_chat_model(reasoning_effort: str | None = None, max_tokens: int | None = None) -> BaseChatModel:
    """reasoning_effort는 OpenAI 호환 추론 모델(Raon 등)에만 넘긴다. 다른 제공자는 이 인자를 받지 않는다.
    max_tokens를 주지 않으면 CHAT_MAX_TOKENS를 쓴다."""
    extra: dict[str, Any] = {}
    if reasoning_effort and settings.chat_provider == "openai":
        extra["reasoning_effort"] = reasoning_effort
    return init_chat_model(
        settings.chat_model,
        model_provider=settings.chat_provider,
        max_tokens=max_tokens or settings.chat_max_tokens,
        timeout=settings.chat_timeout_seconds,
        **_client_kwargs(settings.chat_api_key, settings.chat_base_url),
        **extra,
    )


def _dimension_kwargs(provider: str, dimensions: int) -> dict[str, Any]:
    # 차원을 줄이는 인자 이름이 제공자마다 다르다.
    if provider == "google_genai":
        return {"output_dimensionality": dimensions}
    if provider == "openai":
        return {"dimensions": dimensions}
    return {}


@lru_cache
def get_embeddings() -> Embeddings:
    return init_embeddings(
        settings.embedding_model,
        provider=settings.embedding_provider,
        **_client_kwargs(settings.embedding_api_key, settings.embedding_base_url),
        **_dimension_kwargs(settings.embedding_provider, settings.embedding_dimensions),
    )
