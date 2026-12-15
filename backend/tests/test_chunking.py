import json

from app.chunking import CHUNK_OVERLAP_TOKENS, CHUNK_TOKENS, ENCODING, chunk_post, post_document
from app.config import BACKEND_DIR
from app.models import Comment, Post, Tag
from experiments.chunking import run as experiment


def make_post(title="제목", body="본문", tags=(), comments=()) -> Post:
    """DB 없이 만든 Post. tags는 DB에서 읽을 때처럼 이름순으로 둔다."""
    return Post(
        title=title,
        body=body,
        author="tester",
        tags=[Tag(name=t) for t in sorted(tags)],
        comments=[Comment(author="c", body=b) for b in comments],
    )


def test_document_has_title_tags_body_and_comments():
    post = make_post("malloc 질문", "free가 이상해요", tags=["C", "malloc"], comments=["경계 태그를 보세요"])

    assert post_document(post) == "제목: malloc 질문\n태그: C, malloc\n\nfree가 이상해요\n\n댓글:\n- 경계 태그를 보세요"


def test_short_post_is_one_chunk():
    post = make_post(body="짧은 본문입니다.")

    assert chunk_post(post) == [post_document(post)]


def test_long_post_splits_into_overlapping_windows_within_size():
    sentences = [f"{i}번 문장은 페이지 교체를 설명합니다." for i in range(80)]
    post = make_post(body=" ".join(sentences))

    chunks = chunk_post(post)

    assert len(chunks) > 1
    assert chunks[0].startswith("제목: 제목")
    assert all(len(ENCODING.encode(c)) <= CHUNK_TOKENS for c in chunks)
    # 겹침(28토큰)보다 짧은 문장은 창 경계에 걸려도 어느 한 chunk에는 통째로 들어간다
    for sentence in sentences:
        assert any(sentence in c for c in chunks), sentence


def test_same_chunks_as_experiment_s6_for_every_seed_post():
    """운영 chunk가 실험에서 이긴 S6과 같아야 실험 결과를 운영에 그대로 쓸 수 있다."""
    assert (CHUNK_TOKENS, CHUNK_OVERLAP_TOKENS) == (experiment.TOKEN_SIZE, experiment.TOKEN_OVERLAP)
    raw_posts = json.loads((BACKEND_DIR / "seed" / "posts.json").read_text(encoding="utf-8"))

    for raw in raw_posts:
        post = make_post(raw["title"], raw["body"], raw["tags"], [c["body"] for c in raw["comments"]])
        # 실험은 seed 순서의 태그를 썼다. 운영은 DB에서 이름순으로 읽으므로 같은 순서로 맞춰 비교한다.
        exp_post = experiment.Post(0, raw["title"], sorted(raw["tags"]), raw["body"], [c["body"] for c in raw["comments"]])
        expected = experiment.token_windows(experiment.full_text(exp_post), experiment.TOKEN_SIZE, experiment.TOKEN_OVERLAP)

        assert chunk_post(post) == expected, raw["title"]
