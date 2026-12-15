"""게시글을 RAG 검색 단위(chunk)로 자른다.

chunking 실험(experiments/chunking/)에서 이긴 S6 방식이다. 게시글 전체(제목, 태그, 본문, 댓글)를
한 문자열로 이어 붙이고, 토큰 160개 창을 28개씩 겹치며 자른다. 실험과 같은 결과를 내야 하므로
형식이나 크기를 바꾸려면 실험을 다시 돌린다(tests/test_chunking.py가 같은지 검사한다).
"""

import tiktoken

from app.models import Post

CHUNK_TOKENS = 160  # o200k 기준 한국어 약 300자
CHUNK_OVERLAP_TOKENS = 28  # 창 경계에 걸린 문장이 양쪽 chunk에 모두 들어가도록 겹친다

# OpenAI 토크나이저다. Gemini의 토큰 수와 다르지만 chunk 크기를 재는 단위로만 쓴다.
ENCODING = tiktoken.get_encoding("o200k_base")


def post_document(post: Post) -> str:
    """게시글 하나를 RAG 문서 문자열로 바꾼다. 태그와 댓글은 DB에서 읽은 순서(이름순, 작성순)를 따른다."""
    tags = ", ".join(tag.name for tag in post.tags)
    comments = "\n".join(f"- {comment.body}" for comment in post.comments)
    return f"제목: {post.title}\n태그: {tags}\n\n{post.body}\n\n댓글:\n{comments}"


def split_tokens(text: str, size: int = CHUNK_TOKENS, overlap: int = CHUNK_OVERLAP_TOKENS) -> list[str]:
    """text를 size 토큰짜리 창으로 자른다. 창은 size - overlap 토큰씩 이동한다.

    한글 한 글자가 토큰 여러 개로 나뉠 수 있어서, 창 경계가 글자 중간에 걸리면 그 글자의 조각은 버린다.
    버린 글자는 겹치는 부분 덕분에 이웃 chunk에는 온전히 들어 있다.
    """
    tokens = ENCODING.encode(text)
    step = size - overlap
    return [
        ENCODING.decode_bytes(tokens[start : start + size]).decode("utf-8", errors="ignore")
        for start in range(0, max(len(tokens) - overlap, 1), step)
    ]


def chunk_post(post: Post) -> list[str]:
    """게시글을 chunk 원문 목록으로 자른다. 목록의 순서가 chunks.seq다."""
    return split_tokens(post_document(post))
