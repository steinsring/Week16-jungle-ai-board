from sqlalchemy import select, text

from app.config import settings
from app.db import SessionLocal
from app.models import Chunk, Post


def unit_vector(i: int) -> list[float]:
    """i번째 축 방향의 단위 벡터. 서로 다른 i끼리는 cosine 거리가 1이다."""
    v = [0.0] * settings.embedding_dimensions
    v[i] = 1.0
    return v


def make_post(db, title="글") -> Post:
    post = Post(title=title, body="본문", author="tester")
    db.add(post)
    db.flush()
    return post


def test_embedding_column_has_configured_dimensions(client):
    with SessionLocal() as db:
        column_type = db.scalar(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
            )
        )

    assert column_type == f"vector({settings.embedding_dimensions})"


def test_nearest_chunk_by_cosine_distance(client):
    with SessionLocal() as db:
        post = make_post(db)
        db.add_all(
            [
                Chunk(post_id=post.id, seq=0, text="가까운 chunk", embedding=unit_vector(0)),
                Chunk(post_id=post.id, seq=1, text="먼 chunk", embedding=unit_vector(1)),
            ]
        )
        db.commit()

        query = [0.9, 0.1] + [0.0] * (settings.embedding_dimensions - 2)
        nearest = db.scalars(select(Chunk).order_by(Chunk.embedding.cosine_distance(query)).limit(1)).one()

    assert nearest.text == "가까운 chunk"


def test_deleting_post_deletes_its_chunks(client):
    with SessionLocal() as db:
        kept, removed = make_post(db, "남는 글"), make_post(db, "지울 글")
        db.add_all(
            [
                Chunk(post_id=kept.id, seq=0, text="남음", embedding=unit_vector(0)),
                Chunk(post_id=removed.id, seq=0, text="지워짐", embedding=unit_vector(1)),
            ]
        )
        db.commit()

        db.delete(removed)
        db.commit()

        remaining = db.scalars(select(Chunk.text)).all()

    assert remaining == ["남음"]
