import os

# app을 import하기 전에 테스트 DB로 바꾼다. 환경변수가 .env보다 우선한다.
os.environ["DATABASE_URL"] = "postgresql+psycopg://board:board@localhost:5433/board_test"
os.environ["LANGSMITH_TRACING"] = "false"  # 테스트 실행은 추적하지 않는다

import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import Embeddings

from app import embedding, mcp_server
from app.config import settings
from app.db import Base, engine
from app.main import app


class OfflineEmbeddings(Embeddings):
    """API를 부르지 않는 embedding. 글 저장 API가 백그라운드로 재색인할 때 쓰인다. 받은 입력을 기록한다."""

    def __init__(self):
        self.inputs: list[str] = []

    def embed_documents(self, texts):
        self.inputs += texts
        return [[1.0] + [0.0] * (settings.embedding_dimensions - 1) for _ in texts]

    def embed_query(self, text):
        return self.embed_documents([text])[0]


@pytest.fixture(autouse=True)
def offline_embeddings(monkeypatch) -> OfflineEmbeddings:
    """어떤 테스트도 실제 embedding API를 부르지 않게 한다. 필요한 테스트는 다시 monkeypatch한다."""
    fake = OfflineEmbeddings()
    monkeypatch.setattr(embedding, "get_embeddings", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def offline_generate_chat(monkeypatch):
    """생성 tool(summarize_thread, create_post_draft)이 실제 채팅 LLM을 부르지 않게 한다. 필요한 테스트는 다시 monkeypatch한다."""

    def refuse(**_):
        raise AssertionError("테스트에서 생성 tool이 실제 LLM을 부르려 했다")

    monkeypatch.setattr(mcp_server, "get_chat_model", refuse)


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as c:  # lifespan이 create_all을 실행한다
        yield c
