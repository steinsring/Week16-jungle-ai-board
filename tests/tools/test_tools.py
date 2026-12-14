import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src import chess_analysis, create_app
from src.db import get_db
from src.errors import AppError
from src.posts import create_post
from src.tools import TOOLS, call_tool, handle_tool_call


FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
DRAFT = {"title": "나이트 전개", "body": "포크를 피하고 싶어요."}
MATCH = {"post_id": 1, "title": DRAFT["title"], "score": 0.9}
LINE = {"score": {"unit": "cp", "value": 15}, "pv_uci": ["g1f3"]}


@pytest.fixture(autouse=True)
def board(monkeypatch):
    app = create_app({"DATABASE": ":memory:", "ENABLE_AI": False, "TESTING": True})
    with app.app_context():
        create_post(**DRAFT, author="초보", fen=FEN)
        create_post("퀸 교환", "교환이 좋을까요?", "질문자")
        coach = SimpleNamespace(
            suggest_tags=Mock(return_value={"suggested_tags": ["포크"]}),
            summarize_thread=Mock(
                return_value={
                    "post_id": 1,
                    "summary": "포크를 피하는 방법을 묻습니다.",
                    "comment_count": 0,
                    "key_points": [],
                    "cached": False,
                }
            ),
        )
        rag = SimpleNamespace(
            detect_duplicate=Mock(
                return_value={"matches": [{**MATCH, "reason": "같은 주제입니다."}]}
            ),
            search=Mock(return_value=[{**MATCH, "content": DRAFT["body"]}]),
        )
        monkeypatch.setitem(sys.modules, "src.coach", coach)
        monkeypatch.setitem(sys.modules, "src.rag", rag)
        yield coach, rag


def log():
    return get_db().execute("SELECT * FROM agent_tool_calls ORDER BY id").fetchall()


def test_public_tools_return_matching_text_and_structured_results_and_log_calls(
    board, monkeypatch
):
    coach, rag = board
    engine = Mock(
        return_value={
            "perspective": "white",
            "depth": 16,
            "best_line": LINE,
            "played_line": LINE,
        }
    )
    monkeypatch.setattr(chess_analysis, "analyze_position", engine)
    cases = {
        "search_posts": {"keyword": "나이트"},
        "get_post": {"post_id": 1},
        "suggest_tags": DRAFT,
        "analyze_position": {"fen": FEN, "played_move_uci": "g1f3"},
        "summarize_thread": {"post_id": 1},
        "detect_duplicate": {**DRAFT, "exclude_post_id": 2},
    }
    assert {spec["name"] for spec in TOOLS} == cases.keys()
    for name, args in cases.items():
        result = handle_tool_call(name, args)
        assert result["isError"] is False
        assert result["content"][0]["type"] == "text"
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
        row = log()[-1]
        assert row["tool_name"] == name
        assert row["run_id"] is None and row["step"] is None
        assert row["status"] == "success" and row["duration_ms"] >= 0
        assert row["error_message"] is None
        assert json.loads(row["arguments_json"]) == args
        assert json.loads(row["result_json"]) == result["structuredContent"]
    assert len(log()) == 6
    coach.suggest_tags.assert_called_once_with(**DRAFT)
    coach.summarize_thread.assert_called_once_with(post_id=1)
    engine.assert_called_once_with(**cases["analyze_position"])
    rag.detect_duplicate.assert_called_once_with(**cases["detect_duplicate"])


def test_previous_position_and_post_id_are_not_carried_into_new_calls():
    assert call_tool("get_post", {"post_id": 1})["fen"] == FEN
    assert call_tool("get_post", {"post_id": 2})["fen"] is None
    for name in ("get_post", "analyze_position"):
        with pytest.raises(AppError) as exc:
            call_tool(name, {})
        assert exc.value.code == "INVALID_ARGUMENT"


@pytest.mark.parametrize(
    "name,args,code,field",
    [
        ("unknown", {}, "INVALID_ARGUMENT", "name"),
        ("get_post", {"post_id": 0}, "INVALID_ARGUMENT", "post_id"),
        ("get_post", {"post_id": 3}, "POST_NOT_FOUND", "post_id"),
        ("get_post", {"post_id": 1, "run_id": 2}, "INVALID_ARGUMENT", "run_id"),
        ("search_posts", {"date_from": "2026-02-29"}, "INVALID_ARGUMENT", "date_from"),
        ("suggest_tags", {"title": "  ", "body": "질문"}, "INVALID_ARGUMENT", "title"),
        ("analyze_position", {"fen": "잘못된 위치"}, "INVALID_FEN", "fen"),
        (
            "analyze_position",
            {"fen": FEN, "played_move_uci": "g1g4"},
            "ILLEGAL_MOVE",
            "played_move_uci",
        ),
    ],
)
def test_failed_calls_return_only_a_text_error_and_log_the_reason(
    name, args, code, field
):
    response = handle_tool_call(name, args)
    assert response["isError"] is True and "structuredContent" not in response
    error = json.loads(response["content"][0]["text"])
    assert error["code"] == code and error["field"] == field
    (row,) = log()
    assert row["status"] == "failed" and row["result_json"] is None
    assert row["duration_ms"] >= 0
    assert error["message"] in row["error_message"]
    assert json.loads(row["arguments_json"]) == args


def test_private_search_is_only_available_to_agent_steps(board):
    _, rag = board
    args = {"question": "포크", "exclude_post_id": 2}
    assert handle_tool_call("rag_search", args)["isError"] is True
    rag.search.assert_not_called()
    db = get_db()
    with db:
        run_id = db.execute(
            "INSERT INTO agent_runs(user_query) VALUES ('포크')"
        ).lastrowid
    result = call_tool("rag_search", args, run_id=run_id, step=1)
    assert result == {"matches": rag.search.return_value}
    with pytest.raises(AppError):
        call_tool("rag_search", args, run_id=run_id, step=1)
    rag.search.assert_called_once_with("포크", 2)
    with pytest.raises(AppError):
        call_tool("get_post", {}, run_id=run_id, step=2)
    assert [(row["run_id"], row["step"], row["status"]) for row in log()] == [
        (None, None, "failed"),
        (run_id, 1, "success"),
        (run_id, 2, "failed"),
    ]


def test_invalid_outputs_timeouts_and_service_errors_are_logged_safely(board):
    coach, _ = board
    coach.suggest_tags.side_effect = [
        {"suggested_tags": ["포크", "포크"]},
        TimeoutError(),
        RuntimeError("private detail"),
    ]
    for code in ("LLM_ERROR", "TOOL_TIMEOUT", "LLM_ERROR"):
        with pytest.raises(AppError) as exc:
            call_tool("suggest_tags", DRAFT)
        assert exc.value.code == code
        assert "private detail" not in str(exc.value)
    assert all(
        row["status"] == "failed" and "private detail" not in row["error_message"]
        for row in log()
    )
