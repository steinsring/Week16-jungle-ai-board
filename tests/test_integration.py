"""Exercise application boundaries without contacting external services."""

import json
import os
import shutil

import chess
import pytest

from src import create_app, coach, rag, agent
from src.db import get_db
from src.posts import create_post
from src.samples import seed


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("STOCKFISH_DEPTH", "6")
    return create_app({"DATABASE": ":memory:", "TESTING": True, "OFFLINE": True})


def post(client, url, data=None):
    response = client.post("/api/" + url, json=data)
    assert response.status_code in (200, 201), response.json
    assert response.json["success"] and response.json["error"] is None
    return response.json["data"]


def test_public_pages_and_samples(app):
    c = app.test_client()
    with app.app_context():
        assert seed() == 30
        assert seed() == 0
        assert tuple(
            get_db()
            .execute("SELECT count(*),count(fen) FROM posts WHERE is_sample=1")
            .fetchone()
        ) == (30, 15)
        assert rag.rebuild_index() == 30
    for url in (
        "/",
        "/ask",
        "/posts/1",
        "/assistant",
        "/static/app.js",
        "/static/style.css",
    ):
        assert c.get(url).status_code == 200
    data = post(c, "rag/ask", {"question": "포크를 피하는 방법"})
    assert data["has_evidence"] and data["references"][0]["post_id"] == 2
    assert not post(c, "rag/ask", {"question": "기상예보"})["has_evidence"]
    preview = post(
        c, "positions/validate", {"fen": chess.STARTING_FEN, "played_move_uci": "e2e4"}
    )
    assert "e2e4" in preview["legal_moves"] and " b " in preview["after_fen"]
    assert (
        c.post("/api/positions/validate", json={"fen": "?"}).json["error"]["code"]
        == "INVALID_FEN"
    )


def test_new_reply_refreshes_summary_and_search(app):
    c = app.test_client()
    args = {"title": "나이트 포크", "body": "폰을 어떻게 지키죠?"}
    assert "포크" in post(c, "tags/suggest", args)["suggested_tags"]
    pid = post(c, "posts", dict(args, author="유저", tags=[]))["id"]
    url = f"posts/{pid}"
    assert post(c, url + "/summary")["comment_count"] == 0
    assert post(c, url + "/summary")["cached"]
    post(c, url + "/comments", {"author": "답변", "body": "캐슬링으로 피하세요."})
    new = post(c, url + "/summary")
    assert new["comment_count"] == 1 and not new["cached"]
    assert post(c, "rag/ask", {"question": "캐슬링"})["references"][0]["post_id"] == pid


@pytest.mark.parametrize(
    "has_position,has_sources,expected",
    [
        (True, True, "hybrid"),
        (True, False, "stockfish"),
        (False, True, "rag"),
        (False, False, "insufficient"),
    ],
)
def test_four_analysis_paths(app, has_position, has_sources, expected):
    if has_position and not shutil.which(os.getenv("STOCKFISH_PATH") or "stockfish"):
        pytest.skip("Requires Stockfish")
    with app.app_context():
        if has_sources:
            create_post("포크", "나이트 포크 대응법", "참고")
        pid = create_post(
            "포크",
            "나이트 포크",
            "질문",
            fen=chess.STARTING_FEN if has_position else None,
        )
    c = app.test_client()
    url = f"posts/{pid}/analysis"
    first = post(c, url)
    assert first["analysis_type"] == expected and not first["cached"]
    assert bool(first["engine"]) == has_position
    assert bool(first["references"]) == has_sources
    assert all(r["post_id"] != pid for r in first["references"])
    assert post(c, url)["cached"] == (expected != "insufficient")


@pytest.mark.parametrize(
    "query,intent",
    [
        ("관련 포크 질문", "board_qa"),
        ("비슷한 글이 있나요?", "duplicate_check"),
        ("제목과 태그 추천", "writing_assist"),
        ("1번 댓글 요약", "thread_summary"),
        ("1번 글 분석", "position_analysis"),
    ],
)
def test_assistant_final_response_and_logs(app, query, intent):
    with app.app_context():
        create_post("질문", "포크", "작성자")
    result = post(app.test_client(), "agent/run", {"message": query})
    assert result["intent"] == intent
    assert result["answer"] and 1 <= len(result["tools_used"]) <= 5
    with app.app_context():
        assert (
            get_db().execute("SELECT status FROM agent_runs").fetchone()[0] == "success"
        )
        assert get_db().execute("SELECT count(*) FROM agent_tool_calls").fetchone()[
            0
        ] == len(result["tools_used"])


def test_model_decides_tools_and_ends_loop(app, monkeypatch):
    responses = iter(
        [
            {
                "tool_calls": [
                    {
                        "function": {
                            "name": "search_posts",
                            "arguments": json.dumps({"tag": "fork"}),
                        }
                    }
                ]
            },
            {"content": "포크 관련 글을 찾았습니다."},
        ]
    )
    with app.app_context():
        create_post("질문", "포크", "작성자", ["fork"])
    app.config["OFFLINE"] = False
    monkeypatch.setattr(agent, "complete", lambda *a, **kw: next(responses))
    result = post(app.test_client(), "agent/run", {"message": "포크 글 검색"})
    assert result["tools_used"][0]["name"] == "search_posts"
    assert result["answer"] == "포크 관련 글을 찾았습니다."
    assert result["references"][0]["post_id"] == 1


@pytest.mark.parametrize("repeat,expected", [(True, 1), (False, 5)])
def test_agent_guards(app, monkeypatch, repeat, expected):
    app.config["OFFLINE"] = False
    calls = iter(range(1, 7))

    def plan(messages):
        return "search_posts", {"limit": 1 if repeat else next(calls)}

    monkeypatch.setattr(agent, "_plan", plan)
    result = post(app.test_client(), "agent/run", {"message": "검색"})
    assert result["status"] == "limit_reached" and len(result["tools_used"]) == expected


def test_agent_tool_failure_is_visible(app):
    result = post(app.test_client(), "agent/run", {"message": "33번 댓글 요약"})
    assert result["status"] == "failed"
    assert result["tools_used"][0]["status"] == "failed"
    assert "찾을 수 없" in result["answer"]


def test_failed_model_result_is_not_cached(app, monkeypatch):
    with app.app_context():
        create_post("질문", "포크", "작성자")
    app.config["OFFLINE"] = False
    monkeypatch.setattr(
        rag,
        "search",
        lambda *a, **kw: [
            {"post_id": 2, "title": "근거", "score": 1.0, "content": "자료"}
        ],
    )
    monkeypatch.setattr(coach, "complete", lambda *a, **kw: {"content": "invalid"})
    r = app.test_client().post("/api/posts/1/analysis")
    assert r.status_code == 502 and r.json["error"]["code"] == "LLM_ERROR"
    with app.app_context():
        assert get_db().execute("SELECT count(*) FROM ai_analyses").fetchone()[0] == 0
