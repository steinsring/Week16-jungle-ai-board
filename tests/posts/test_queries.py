import json
from pathlib import Path

import pytest
from jsonschema import FormatChecker, validate

from src.db import get_db
from src.errors import AppError
from src.posts import get_post, search_posts


@pytest.fixture(autouse=True)
def threads(app):
    with app.app_context():
        get_db().executescript("""
            INSERT INTO posts (title, body, author, created_at, is_sample) VALUES
            ('퀸이 위험해요', '도와주세요', 'a', '2026-12-01 00:00:00', 1),
            ('나이트 포크', '퀸과 킹을 공격해요', 'b', '2026-12-02 23:59:59', 0),
            ('폰 승진', '99% 이겼는데', 'c', '2026-12-02 23:59:59', 0);
            INSERT INTO tags (name) VALUES ('Opening'), ('포크');
            INSERT INTO post_tags (post_id, tag_id) VALUES (1,1), (2,2), (2,1);
            INSERT INTO comments (post_id, author, body) VALUES
            (2,'a','수비를 고려하세요.'), (2,'b','감사합니다.');
            INSERT INTO ai_analyses
                (post_id, analysis_type, llm_result, references_json, model_name)
            VALUES (1, 'rag', '{}', '[{"post_id":2}]', 'test');
        """)


def test_board_lists_newest_first_and_paginates_filtered_results(client):
    response = client.get("/api/post?page=2&size=1&unanswered=1")
    assert response.status_code == 200
    data = response.json["data"]
    assert data["pagination"] == {
        "page": 2,
        "size": 1,
        "total_items": 2,
        "total_pages": 2,
    }
    assert data["items"] == [
        {
            "id": 1,
            "title": "퀸이 위험해요",
            "author": "a",
            "created_at": "2026-12-01T00:00:00Z",
            "has_analysis": True,
            "is_sample": True,
            "comment_count": 0,
            "has_position": False,
            "tags": ["Opening"],
        }
    ]
    assert [i["id"] for i in client.get("/api/post").json["data"]["items"]] == [3, 2, 1]
    assert client.get("/api/post?page=2").json["data"]["items"] == []


def test_board_searches_comments_and_exact_tags_with_literal_keywords(client):
    data = client.get("/api/post?keyword=수비&tag=opening").json["data"]
    assert [item["id"] for item in data["items"]] == [2]
    assert data["items"][0]["comment_count"] == 2
    assert client.get("/api/post?tag=open").json["data"]["items"] == []
    assert (
        client.get("/api/post?keyword=%25").json["data"]["pagination"]["total_items"]
        == 1
    )


def test_mcp_results_match_schemas_and_inclusive_date_filters(app):
    schemas = Path(__file__).resolve().parents[2] / "docs/mcp-tools.json"
    tools = json.loads(schemas.read_text(encoding="utf-8"))["tools"]
    outputs = {tool["name"]: tool["outputSchema"] for tool in tools}
    with app.app_context():
        found = search_posts("퀸", "opening", "2026-12-01", "2026-12-02")
        assert [post["id"] for post in found["items"]] == [2, 1]
        assert search_posts("수비") == {"items": []}
        assert search_posts(date_to="2026-12-01")["items"] == found["items"][1:]
        assert search_posts("퀸", limit=1)["items"] == found["items"][:1]
        thread = get_post(2)
    assert [c["author"] for c in thread["comments"]] == ["a", "b"]
    assert thread["tags"] == ["포크", "Opening"]
    validate(found, outputs["search_posts"], format_checker=FormatChecker())
    validate(thread, outputs["get_post"], format_checker=FormatChecker())


@pytest.mark.parametrize(
    "args",
    [
        {"limit": True},
        {"limit": 21},
        {"limit": 0},
        {"tag": " "},
        {"date_from": "2026-02-29"},
        {"date_to": "20260101"},
        {"date_from": "2026-12-01", "date_to": "2026-11-30"},
    ],
)
def test_mcp_rejects_invalid_filters(app, args):
    with app.app_context(), pytest.raises(AppError) as exc:
        search_posts(**args)
    assert exc.value.code == "INVALID_ARGUMENT"


@pytest.mark.parametrize(
    "path,status",
    [
        ("/api/post?page=0", 400),
        ("/api/post?size=abc", 400),
        ("/api/post?unanswered=no", 400),
        ("/api/post/999", 404),
        ("/api/post/0", 400),
        ("/api/post/99999999999999999999", 400),
        ("/api/unknown", 404),
    ],
)
def test_board_errors_have_a_json_envelope(client, path, status):
    response = client.get(path)
    assert response.status_code == status
    assert response.json["success"] is False
    assert response.json["data"] is None
    assert response.json["error"]["code"] and response.json["error"]["message"]
