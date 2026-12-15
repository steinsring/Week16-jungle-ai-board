import pytest
from langchain_core.embeddings import Embeddings
from sqlalchemy import select

from app import embedding
from app.chunking import chunk_post
from app.config import settings
from app.db import SessionLocal
from app.index import reindex_all, reindex_post
from app.models import Chunk, Post


class FakeEmbeddings(Embeddings):
    """API를 부르지 않는 embedding. 받은 입력을 기록하고, fail_times번은 error로 실패한다."""

    def __init__(self, error: str | None = None, fail_times: int = 0):
        self.inputs: list[str] = []
        self.error, self.fail_times = error, fail_times

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError(self.error)
        self.inputs += texts
        return [[1.0] + [0.0] * (settings.embedding_dimensions - 1) for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def add_post(db, title: str, body: str) -> Post:
    post = Post(title=title, body=body, author="tester")
    db.add(post)
    db.commit()
    return post


def stored_texts(db, post_id: int) -> list[str]:
    return list(db.scalars(select(Chunk.text).where(Chunk.post_id == post_id).order_by(Chunk.seq)))


LONG_BODY = " ".join(f"{i}번 문장은 페이지 교체를 설명합니다." for i in range(80))


def test_reindex_all_stores_chunks_of_every_post_with_document_prefix(client):
    fake = FakeEmbeddings()
    with SessionLocal() as db:
        short, long = add_post(db, "짧은 글", "본문"), add_post(db, "긴 글", LONG_BODY)

        count = reindex_all(db, fake)

        assert stored_texts(db, short.id) == chunk_post(short)
        assert stored_texts(db, long.id) == chunk_post(long)
        assert count == len(chunk_post(short)) + len(chunk_post(long))
        assert fake.inputs == [f"title: none | text: {t}" for t in chunk_post(short) + chunk_post(long)]


def test_reindex_post_replaces_only_that_post(client):
    with SessionLocal() as db:
        edited, other = add_post(db, "고칠 글", LONG_BODY), add_post(db, "다른 글", "본문")
        reindex_all(db, FakeEmbeddings())
        other_ids = list(db.scalars(select(Chunk.id).where(Chunk.post_id == other.id)))

        edited.body = "고친 짧은 본문"
        db.commit()
        reindex_post(db, edited.id, FakeEmbeddings())

        assert stored_texts(db, edited.id) == chunk_post(edited)
        assert list(db.scalars(select(Chunk.id).where(Chunk.post_id == other.id))) == other_ids


def test_failed_embedding_keeps_existing_chunks(client):
    with SessionLocal() as db:
        add_post(db, "글", LONG_BODY)
        reindex_all(db, FakeEmbeddings())
        before = list(db.scalars(select(Chunk.text).order_by(Chunk.id)))

        with pytest.raises(RuntimeError):
            reindex_all(db, FakeEmbeddings(error="서버 오류", fail_times=1))

        assert list(db.scalars(select(Chunk.text).order_by(Chunk.id))) == before


def test_reindex_missing_post_does_nothing(client):
    with SessionLocal() as db:
        assert reindex_post(db, 9999, FakeEmbeddings()) == 0


def test_embed_documents_waits_and_retries_on_per_minute_limit(monkeypatch):
    waits = []
    monkeypatch.setattr(embedding.time, "sleep", waits.append)
    fake = FakeEmbeddings(error="429 RESOURCE_EXHAUSTED: embed_content_free_tier_requests per minute", fail_times=2)

    vectors = embedding.embed_documents(["가", "나"], fake)

    assert len(vectors) == 2
    assert waits == [embedding.RATE_LIMIT_WAIT_SECONDS] * 2


def test_embed_documents_stops_at_once_on_daily_limit(monkeypatch):
    monkeypatch.setattr(embedding.time, "sleep", lambda s: pytest.fail("하루 한도는 기다려도 풀리지 않는다"))
    fake = FakeEmbeddings(error="429 RESOURCE_EXHAUSTED: GenerateRequestsPerDayPerProjectPerModel", fail_times=1)

    with pytest.raises(embedding.DailyQuotaExceeded):
        embedding.embed_documents(["가"], fake)


def test_query_input_uses_question_answering_prefix():
    assert embedding.query_input("malloc이 뭐예요?") == "task: question answering | query: malloc이 뭐예요?"
