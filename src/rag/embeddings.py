"""Search embeddings and an explicit local development substitute."""

import hashlib
import re
from unicodedata import normalize

import httpx
import numpy as np
from flask import current_app

from src.errors import AppError

MODEL = "gemini-embedding-2"
DIMENSION = 768
LOCAL_MODEL = "offline-lexical-v2"
LOCAL_DIMENSION = 8192
_ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:batchEmbedContents"


def settings():
    if current_app.config.get("OFFLINE"):
        return LOCAL_MODEL, LOCAL_DIMENSION
    return MODEL, DIMENSION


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


def _lexical(texts):
    # Fixed hashing keeps persisted vectors compatible across Python processes.
    vectors = np.zeros((len(texts), LOCAL_DIMENSION), dtype=np.float32)
    for row, text in zip(vectors, texts):
        for term in terms(text):
            digest = hashlib.blake2b(term.encode(), digest_size=4).digest()
            row[int.from_bytes(digest) % LOCAL_DIMENSION] += 1
    return vectors


def _gemini(texts):
    key = current_app.config.get("GEMINI_API_KEY")
    if not key:
        raise AppError(
            "SEARCH_UNAVAILABLE", "Gemini 검색 키가 설정되지 않았습니다.", 503
        )
    requests = [
        {
            "model": f"models/{MODEL}",
            "content": {"parts": [{"text": text}]},
            "outputDimensionality": DIMENSION,
        }
        for text in texts
    ]
    try:
        response = httpx.post(
            _ENDPOINT,
            headers={"x-goog-api-key": key},
            json={"requests": requests},
            timeout=20,
        )
        response.raise_for_status()
        vectors = np.asarray(
            [item["values"] for item in response.json()["embeddings"]],
            dtype=np.float32,
        )
        if vectors.shape != (len(texts), DIMENSION) or not np.isfinite(vectors).all():
            raise ValueError
        norms = np.linalg.norm(vectors, axis=1)
        if not np.isfinite(norms).all() or not norms.all():
            raise ValueError
        return vectors
    except httpx.TimeoutException:
        raise AppError(
            "TOOL_TIMEOUT", "검색 벡터 생성 시간이 초과되었습니다.", 504
        ) from None
    except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
        raise AppError(
            "SEARCH_UNAVAILABLE", "검색 벡터를 생성할 수 없습니다.", 503
        ) from None


def embed(texts):
    """Return unit vectors for cosine similarity by FAISS inner product."""
    if current_app.config.get("OFFLINE"):
        vectors = _lexical(texts)
    else:
        vectors = np.vstack(
            [_gemini(texts[i : i + 32]) for i in range(0, len(texts), 32)]
        )
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.maximum(norms, np.finfo(np.float32).tiny)


def documents(chunks):
    if current_app.config.get("OFFLINE"):
        return embed([f"{title}\n{content}" for title, content in chunks])
    return embed([f"title: {title} | text: {content}" for title, content in chunks])


def query(question):
    if current_app.config.get("OFFLINE"):
        return embed([question])
    return embed([f"task: search result | query: {question}"])
