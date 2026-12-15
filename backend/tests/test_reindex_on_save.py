"""글이나 댓글을 저장하면 응답 뒤 그 글의 chunk를 다시 만든다. TestClient는 응답을 돌려주기 전에 백그라운드 작업까지 끝낸다."""

import logging

from langchain_core.embeddings import Embeddings
from sqlalchemy import select

from app import embedding
from app.db import SessionLocal
from app.models import Chunk


def chunk_texts(post_id: int) -> list[str]:
    with SessionLocal() as db:
        return list(db.scalars(select(Chunk.text).where(Chunk.post_id == post_id).order_by(Chunk.seq)))


def create_post(client, body: str = "작은 문제부터 표를 채운다") -> int:
    res = client.post("/api/posts", json={"title": "DP 점화식", "body": body, "author": "tester", "tags": ["dp"]})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_new_post_is_indexed(client, offline_embeddings):
    post_id = create_post(client)

    texts = chunk_texts(post_id)
    assert len(texts) == 1
    assert texts[0].startswith("제목: DP 점화식\n태그: dp")
    assert offline_embeddings.inputs == [f"title: none | text: {texts[0]}"]


def test_new_comment_reindexes_its_post(client):
    post_id = create_post(client)

    res = client.post(f"/api/posts/{post_id}/comments", json={"body": "bottom-up이 더 편해요", "author": "jungle"})

    assert res.status_code == 201
    assert "- bottom-up이 더 편해요" in "".join(chunk_texts(post_id))


def test_post_is_saved_even_if_embedding_fails(client, monkeypatch, caplog):
    class BrokenEmbeddings(Embeddings):
        def embed_documents(self, texts):
            raise RuntimeError("embedding API 장애")

        def embed_query(self, text):
            raise RuntimeError("embedding API 장애")

    monkeypatch.setattr(embedding, "get_embeddings", BrokenEmbeddings)

    with caplog.at_level(logging.ERROR, logger="app.index"):
        post_id = create_post(client)

    assert client.get(f"/api/posts/{post_id}").status_code == 200
    assert chunk_texts(post_id) == []
    assert f"게시글 {post_id} 재색인 실패" in caplog.text
