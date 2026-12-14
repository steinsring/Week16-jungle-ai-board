from src.rag.documents import chunks, split


def test_preserves_the_original_text_with_100_token_overlap():
    text = "가" * 400 + "나" * 100 + "다" * 400
    assert list(split(text)) == [text[:500], text[400:]]
    assert list(split(text[:500])) == [text[:500]]
    assert list(split("a" * 2001)) == ["a" * 2000, "a" * 401]


def test_includes_only_public_thread_fields():
    post = {
        "title": "전개",
        "body": "어떻게 하나요?",
        "tags": ["오프닝", "전략"],
        "comments": [{"author": "누군가", "body": "나이트부터"}],
        "summary": "자동 요약",
        "analysis": "자동 분석",
    }
    assert chunks(post) == ["전개\n어떻게 하나요?\n#오프닝 #전략\n댓글: 나이트부터"]
