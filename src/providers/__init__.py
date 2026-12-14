"""Per-application defaults with independent overrides for chat and retrieval."""

from flask import Flask, current_app

from .embeddings import EmbeddingProvider, GeminiEmbedding, LexicalEmbedding
from .llm import GeminiLLM, LLMProvider, OfflineLLM


def init_app(app: Flask) -> None:
    config = app.config
    key = config.get("GEMINI_API_KEY")
    if not key:
        config["OFFLINE"] = True
    if config.get("OFFLINE"):
        config.setdefault("LLM_PROVIDER", OfflineLLM())
        config.setdefault("EMBEDDING_PROVIDER", LexicalEmbedding())
    else:
        config.setdefault("LLM_PROVIDER", GeminiLLM(key, config["LLM_MODEL"]))
        config.setdefault("EMBEDDING_PROVIDER", GeminiEmbedding(key))


def get_llm() -> LLMProvider:
    return current_app.config["LLM_PROVIDER"]


def get_embeddings() -> EmbeddingProvider:
    return current_app.config["EMBEDDING_PROVIDER"]
