"""RAG 색인: 게시글을 chunk로 잘라 embedding하고 chunks 테이블에 저장한다.

실행: uv run python -m app.index            전체 재색인 (embedding 모델을 바꿨거나 색인이 빠졌을 때)
      uv run python -m app.index --post 3   글 하나만 재색인

embedding을 모두 받은 뒤에 기존 chunk를 지우고 새로 넣는다. API가 중간에 실패하면 기존 색인이 그대로 남는다.
"""

import argparse

from langchain_core.embeddings import Embeddings
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.chunking import chunk_post
from app.db import SessionLocal, create_tables
from app.embedding import embed_documents
from app.models import Chunk, Post


def _chunk_rows(post: Post, texts: list[str], vectors: list[list[float]]) -> list[Chunk]:
    return [Chunk(post_id=post.id, seq=seq, text=t, embedding=v) for seq, (t, v) in enumerate(zip(texts, vectors))]


def reindex_post(db: Session, post_id: int, embeddings: Embeddings | None = None) -> int:
    """글 하나의 chunk를 다시 만든다. 글이 없으면(이미 지워졌으면) 아무것도 하지 않는다. 저장한 chunk 수를 돌려준다."""
    post = db.get(Post, post_id)
    if post is None:
        return 0
    texts = chunk_post(post)
    vectors = embed_documents(texts, embeddings)

    db.execute(delete(Chunk).where(Chunk.post_id == post_id))
    db.add_all(_chunk_rows(post, texts, vectors))
    db.commit()
    return len(texts)


def reindex_all(db: Session, embeddings: Embeddings | None = None) -> int:
    """모든 글의 chunk를 다시 만든다. 저장한 chunk 수를 돌려준다."""
    posts = db.scalars(select(Post).order_by(Post.id).options(selectinload(Post.tags), selectinload(Post.comments))).all()
    texts_per_post = [chunk_post(p) for p in posts]
    vectors = embed_documents([t for texts in texts_per_post for t in texts], embeddings)

    db.execute(delete(Chunk))
    start = 0
    for post, texts in zip(posts, texts_per_post):
        db.add_all(_chunk_rows(post, texts, vectors[start : start + len(texts)]))
        start += len(texts)
    db.commit()
    return len(vectors)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--post", type=int, help="이 글만 재색인")
    args = parser.parse_args()

    create_tables()
    with SessionLocal() as db:
        if args.post is not None:
            count = reindex_post(db, args.post)
            print(f"게시글 {args.post}: chunk {count}개를 저장했습니다.")
        else:
            posts = db.query(Post).count()
            count = reindex_all(db)
            print(f"게시글 {posts}개에서 chunk {count}개를 저장했습니다.")


if __name__ == "__main__":
    main()
