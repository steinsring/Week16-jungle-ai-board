import math

import pytest
from langchain_core.embeddings import Embeddings

from app.config import settings
from app.db import SessionLocal
from app.models import Chunk, Post
from app.retriever import retrieve, retrieve_by_vector


def vec(x: float, y: float) -> list[float]:
    """앞 두 축만 쓰는 768차원 단위 벡터. 두 벡터의 cosine 유사도는 2차원에서 계산한 값과 같다."""
    norm = math.hypot(x, y)
    return [x / norm, y / norm] + [0.0] * (settings.embedding_dimensions - 2)


def add_post(db, title: str, chunk_vectors: list[list[float]]) -> Post:
    post = Post(title=title, body="본문", author="tester")
    db.add(post)
    db.flush()
    db.add_all(Chunk(post_id=post.id, seq=i, text=f"{title} {i}", embedding=v) for i, v in enumerate(chunk_vectors))
    db.commit()
    return post


QUERY = vec(1, 0)


def test_groups_chunks_by_post_in_order_of_best_chunk(client):
    with SessionLocal() as db:
        a = add_post(db, "A", [vec(1, 0.5), vec(0, 1)])  # 0번 chunk가 세 번째로 가깝다
        b = add_post(db, "B", [vec(1, 0.1), vec(1, 0.3)])  # 첫 번째와 두 번째로 가까운 chunk

        posts = retrieve_by_vector(db, QUERY)

    assert [p.post_id for p in posts] == [b.id, a.id]
    assert [p.title for p in posts] == ["B", "A"]
    # 글 안의 chunk도 유사도 순서다
    assert [c.seq for c in posts[0].chunks] == [0, 1]
    assert posts[0].similarity == posts[0].chunks[0].similarity


def test_similarity_is_cosine(client):
    with SessionLocal() as db:
        add_post(db, "같은 방향", [vec(1, 0)])
        add_post(db, "60도", [vec(0.5, math.sqrt(3) / 2)])

        posts = retrieve_by_vector(db, QUERY)

    assert [p.similarity for p in posts] == [pytest.approx(1.0), pytest.approx(0.5)]


def test_returns_at_most_k_posts(client):
    with SessionLocal() as db:
        for i in range(4):
            add_post(db, f"글{i}", [vec(1, i)])

        posts = retrieve_by_vector(db, QUERY, k_posts=2)

    assert [p.title for p in posts] == ["글0", "글1"]


def test_only_top_k_chunks_are_candidates(client):
    with SessionLocal() as db:
        add_post(db, "가까운 글", [vec(1, 0.1 * i) for i in range(3)])
        add_post(db, "먼 글", [vec(0, 1)])

        posts = retrieve_by_vector(db, QUERY, k_chunks=3)

    # 후보 chunk 3개가 모두 한 글에서 나와서, 먼 글은 후보에 들지 못한다
    assert [p.title for p in posts] == ["가까운 글"]
    assert len(posts[0].chunks) == 3


def test_empty_index_returns_nothing(client):
    with SessionLocal() as db:
        assert retrieve_by_vector(db, QUERY) == []


class RecordingEmbeddings(Embeddings):
    def __init__(self):
        self.queries: list[str] = []

    def embed_documents(self, texts):
        raise AssertionError("검색은 질문만 embedding한다")

    def embed_query(self, text):
        self.queries.append(text)
        return QUERY


def test_retrieve_embeds_question_with_query_prefix(client):
    fake = RecordingEmbeddings()
    with SessionLocal() as db:
        add_post(db, "글", [vec(1, 0)])

        posts = retrieve(db, "malloc이 뭐예요?", embeddings=fake)

    assert fake.queries == ["task: question answering | query: malloc이 뭐예요?"]
    assert [p.title for p in posts] == ["글"]
