import json
from pathlib import Path

import jsonschema
import pytest
from src import create_app
from src.errors import AppError
from src.posts import create_comment, create_post
from src.rag import index_post, search, detect_duplicate
from src.samples import seed


@pytest.fixture
def app():
    app = create_app(
        {
            "DATABASE": ":memory:",
            "ENABLE_AI": False,
            "OFFLINE": True,
            "INDEX_POST": index_post,
        }
    )
    with app.app_context():
        yield app


def test_empty_or_excluded_corpus_needs_no_provider(app):
    pid = create_post("오프닝", "실전 예", "작성")
    app.config.update(OFFLINE=False, GEMINI_API_KEY=None)
    assert search("오프닝", pid) == []
    with pytest.raises(AppError) as exc:
        search("오프닝")
    assert exc.value.code == "SEARCH_UNAVAILABLE"


def test_recovers_unindexed_comment_and_respects_threshold(app):
    pid = create_post("장점", "비숍", "작성")
    assert search("패스폰") == []
    create_comment(pid, "작성", "패스폰을 지킬 때.", reindex=False)
    assert search("패스폰")[0]["post_id"] == pid
    app.config["RAG_MIN_SCORE"] = 0.99
    assert search("패스폰") == []


def test_excludes_all_chunks_of_self_before_ranking_and_groups_at_most_five(app):
    current = create_post("캐슬링", "캐슬링 " * 1200, "작성")
    other = create_post("캐슬링", "캐슬링 " * 1200, "작성")
    create_post("캐슬링", "방법 킹안전", "작성")
    matches = search("캐슬링", exclude_post_id=current)
    assert [match["post_id"] for match in matches] == [other]
    assert matches[0]["content"].count("캐슬링") < 1200


def test_duplicate_matches_follow_mcp_contract_and_cite_common_terms(app):
    ids = [create_post("앙파상", f"폰을 잡는 {n}번째 수", "작성") for n in range(6)]
    result = detect_duplicate("앙파상을", "폰으로", exclude_post_id=ids[-1])
    specs = json.loads(
        (Path(__file__).resolve().parents[2] / "docs/mcp-tools.json").read_text()
    )
    schema = next(
        t["outputSchema"] for t in specs["tools"] if t["name"] == "detect_duplicate"
    )
    jsonschema.validate(result, schema)
    assert len({item["post_id"] for item in result["matches"]}) == 3
    for match in result["matches"]:
        assert match["post_id"] != ids[-1]
        assert "앙파상" in match["reason"]


def test_demo_questions_match_specific_topics_and_reject_off_topic_queries(app):
    seed()
    assert "포크" in search("포크를 피하는 방법을 설명한 글을 찾아줘.")[0]["title"]
    assert search("서울의 날씨는 어떨까요?") == []
    assert detect_duplicate("주말에", "무엇을 먹을까요?") == {"matches": []}


@pytest.mark.parametrize(
    "query,exclude", [("", None), (None, None), ("체스", True), ("전략", -2)]
)
def test_invalid_arguments_fail_before_retrieval(app, query, exclude):
    with pytest.raises(AppError) as exc:
        search(query, exclude)
    assert exc.value.code == "INVALID_ARGUMENT"
