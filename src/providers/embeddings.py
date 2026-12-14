"""Produce unit vectors for cosine similarity via FAISS inner product."""

import hashlib
import re
from dataclasses import dataclass, field
from typing import Protocol
from unicodedata import normalize

import httpx
import numpy as np

from src.errors import AppError


class EmbeddingProvider(Protocol):
    model_name: str
    dimension: int
    lexical: bool

    def documents(self, chunks: list[tuple[str, str]]) -> np.ndarray: ...

    def query(self, question: str) -> np.ndarray: ...


def _normalize(vectors):
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.maximum(norms, np.finfo(np.float32).tiny)


def terms(text):
    """Approximate Korean noun stems, keeping single-syllable chess pieces."""
    words = re.findall(r"[가-힣]+|[a-z0-9]+", normalize("NFKC", text).casefold())
    result = set()
    for word in words:
        word = re.sub(
            r"(?<=[가-힣])(에서|으로|처럼|에게|하면|은|는|이|가|을|를|에|로|과|와|의|도|만)$",
            "",
            word,
        )
        if len(word) == 1 and word not in "퀸킹룩폰핀백흑":
            continue
        if word not in {
            "어떻게",
            "어떤",
            "어떨까요",
            "무엇",
            "할까요",
            "하나요",
            "되나요",
            "궁금해요",
            "있어요",
            "댓글",
            "언제",
            "방법",
            "질문",
            "알려줘",
            "찾아줘",
            "설명해줘",
            "관련",
            "체스",
            "있나요",
            "좋을까요",
        }:
            result.add(word)
    return result


class LexicalEmbedding:
    model_name = "offline-lexical-v2"
    dimension = 8192
    lexical = True

    def _embed(self, texts):
        # Fixed hashing keeps persisted vectors compatible across Python processes.
        vectors = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row, text in zip(vectors, texts):
            for term in terms(text):
                digest = hashlib.blake2b(term.encode(), digest_size=4).digest()
                row[int.from_bytes(digest) % self.dimension] += 1
        return _normalize(vectors)

    def documents(self, chunks):
        return self._embed([f"{title}\n{content}" for title, content in chunks])

    def query(self, question):
        return self._embed([question])


@dataclass
class GeminiEmbedding:
    api_key: str = field(repr=False)
    model_name = "gemini-embedding-2"
    dimension = 768
    lexical = False

    def _batch(self, texts):
        if not self.api_key:
            raise AppError(
                "SEARCH_UNAVAILABLE", "Gemini 검색 키가 설정되지 않았습니다.", 503
            )
        requests = [
            {
                "model": f"models/{self.model_name}",
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": self.dimension,
            }
            for text in texts
        ]
        try:
            response = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:batchEmbedContents",
                headers={"x-goog-api-key": self.api_key},
                json={"requests": requests},
                timeout=20,
            )
            response.raise_for_status()
            vectors = np.asarray(
                [item["values"] for item in response.json()["embeddings"]],
                dtype=np.float32,
            )
            if vectors.shape != (len(texts), self.dimension):
                raise ValueError
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            if not np.isfinite(norms).all() or not norms.all():
                raise ValueError
            return vectors / norms
        except httpx.TimeoutException:
            raise AppError(
                "TOOL_TIMEOUT", "검색 벡터 생성 시간이 초과되었습니다.", 504
            ) from None
        except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
            raise AppError(
                "SEARCH_UNAVAILABLE", "검색 벡터를 생성할 수 없습니다.", 503
            ) from None

    def documents(self, chunks):
        texts = [f"title: {title} | text: {content}" for title, content in chunks]
        if not texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        return np.vstack(
            [self._batch(texts[i : i + 32]) for i in range(0, len(texts), 32)]
        )

    def query(self, question):
        return self._batch([f"task: search result | query: {question}"])
