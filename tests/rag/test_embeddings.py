import httpx
import numpy as np
import pytest
from flask import Flask

from src.errors import AppError
from src.rag import embeddings


@pytest.fixture
def app(monkeypatch):
    app = Flask(__name__)
    app.config.update(OFFLINE=False, GEMINI_API_KEY="fake-key")
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: pytest.fail("network disabled"))
    with app.app_context():
        yield app


def test_local_vectors_can_match_korean_particles(app):
    app.config["OFFLINE"] = True
    results = embeddings.documents([("퀸을", "포크로"), ("캐슬링을", "안전하게")])
    scores = embeddings.query("퀸은 포크를") @ results.T
    np.testing.assert_allclose(scores, [[1, 0]], atol=1e-6)


def test_batches_distinct_documents_and_uses_search_query_format(app, monkeypatch):
    batches = []

    def post(url, *, headers, json, timeout):
        assert url.endswith("/models/gemini-embedding-2:batchEmbedContents")
        assert headers["x-goog-api-key"] == "fake-key"
        batch = json["requests"]
        assert all(item["model"] == "models/gemini-embedding-2" for item in batch)
        assert all(item["outputDimensionality"] == 768 for item in batch)
        batches.append([item["content"]["parts"][0]["text"] for item in batch])
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"embeddings": [{"values": [2.0] * 768}] * len(batch)},
        )

    monkeypatch.setattr(httpx, "post", post)
    docs = embeddings.documents([("캐슬링", "방법"), ("포크", "피하기")])
    vector = embeddings.query("비숍은?")
    assert batches == [
        ["title: 캐슬링 | text: 방법", "title: 포크 | text: 피하기"],
        ["task: search result | query: 비숍은?"],
    ]
    assert docs.shape == (2, 768)
    np.testing.assert_allclose(docs @ vector.T, [[1], [1]], atol=1e-5)


@pytest.mark.parametrize("values", [[], [0] * 768, ["NaN"] * 768, [1] * 767])
def test_rejects_invalid_vectors(app, monkeypatch, values):
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "https://example.org"),
        json={"embeddings": [{"values": values}]},
    )
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: response)
    with pytest.raises(AppError) as exc:
        embeddings.query("핀")
    assert exc.value.code == "SEARCH_UNAVAILABLE"


def test_missing_key_never_falls_back_to_local_search(app):
    app.config["GEMINI_API_KEY"] = None
    with pytest.raises(AppError) as exc:
        embeddings.query("핀")
    assert exc.value.status == 503
