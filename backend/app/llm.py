"""채팅 모델과 embedding 모델을 만드는 단 하나의 장소.

제공자는 .env의 CHAT_MODEL / EMBEDDING_MODEL("제공자:모델")로 고른다.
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
def get_chat_model() -> BaseChatModel:
    return init_chat_model(
        settings.chat_model,
        **_client_kwargs(settings.chat_api_key, settings.chat_base_url),
    )


@lru_cache
def get_embeddings() -> Embeddings:
    return init_embeddings(
        settings.embedding_model,
        **_client_kwargs(settings.embedding_api_key, settings.embedding_base_url),
    )
