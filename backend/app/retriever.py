"""RAG 검색(밀집 리트리버): 질문 embedding과 chunk embedding을 cosine으로 비교해 가까운 글을 찾는다.

DB로 나가는 SQL은 다음과 같다(pgvector의 <=>가 cosine 거리).

    SELECT chunks.id, chunks.post_id, chunks.seq, chunks.text, posts.title,
           1 - (chunks.embedding <=> :q) AS similarity
    FROM chunks JOIN posts ON posts.id = chunks.post_id
    ORDER BY chunks.embedding <=> :q
    LIMIT :k_chunks

가까운 chunk k_chunks개를 가져와 글 단위로 묶고, 가장 가까운 chunk의 유사도 순으로 글 k_posts개를 돌려준다.
같은 글의 chunk가 상위를 여럿 차지해도 글 목록은 겹치지 않는다(MMR 같은 재선택은 하지 않는다).
임계값으로 거르지 않는다. "근거 부족" 판정은 쓰는 쪽(답변 생성)이 similarity를 보고 한다.
"""

from dataclasses import dataclass, field

from langchain_core.embeddings import Embeddings
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.embedding import embed_query
from app.models import Chunk, Post

K_CHUNKS = 10  # 후보 chunk 수
K_POSTS = 5  # 돌려줄 글 수


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: int
    seq: int
    text: str
    similarity: float  # cosine 유사도. 1이면 같은 방향, 클수록 가깝다


@dataclass
class RetrievedPost:
    post_id: int
    title: str
    similarity: float  # 이 글에서 가장 가까운 chunk의 유사도
    chunks: list[RetrievedChunk] = field(default_factory=list)  # 후보에 든 이 글의 chunk, 유사도 순


def retrieve(
    db: Session,
    question: str,
    *,
    k_posts: int = K_POSTS,
    k_chunks: int = K_CHUNKS,
    embeddings: Embeddings | None = None,
) -> list[RetrievedPost]:
    """질문과 가까운 글을 찾는다. 질문 embedding에 API 호출이 한 번 든다."""
    return retrieve_by_vector(db, embed_query(question, embeddings), k_posts=k_posts, k_chunks=k_chunks)


def retrieve_by_vector(
    db: Session, query_vector: list[float], *, k_posts: int = K_POSTS, k_chunks: int = K_CHUNKS
) -> list[RetrievedPost]:
    distance = Chunk.embedding.cosine_distance(query_vector)
    rows = db.execute(
        select(Chunk.id, Chunk.post_id, Chunk.seq, Chunk.text, Post.title, (1 - distance).label("similarity"))
        .join(Post, Post.id == Chunk.post_id)
        .order_by(distance)
        .limit(k_chunks)
    ).all()

    posts: dict[int, RetrievedPost] = {}  # dict는 넣은 순서를 지키므로, 처음 나온 순서 = 최고 유사도 순서
    for row in rows:
        post = posts.get(row.post_id)
        if post is None:
            post = posts[row.post_id] = RetrievedPost(row.post_id, row.title, row.similarity)
        post.chunks.append(RetrievedChunk(row.id, row.seq, row.text, row.similarity))
    return list(posts.values())[:k_posts]
