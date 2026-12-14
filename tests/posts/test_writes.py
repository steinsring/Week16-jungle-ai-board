import pytest

from src.db import get_db
from src.posts import create_comment, create_post, get_post


QUESTION = {"title": " 나이트 전개 ", "body": "어떤 수가 나을까요?", "author": " 초보 "}
COMMENT = {"author": "기사", "body": "중앙을 지키는 수가 좋겠어요."}
FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def test_post_and_comment_are_visible_to_indexer_after_commit(app, client):
    indexed = []

    def index(post_id):
        with app.app_context():
            indexed.append(get_post(post_id))

    app.config["INDEX_POST"] = index
    response = client.post(
        "/api/posts", json={**QUESTION, "tags": [" knight ", "Knight", "오프닝"]}
    )
    assert response.status_code == 201
    assert response.json == {"data": {"id": 1}, "success": True, "error": None}
    reply = client.post("/api/posts/1/comments", json=COMMENT)
    assert reply.status_code == 201
    thread = client.get("/api/post/1").json["data"]
    assert thread["comments"] == [reply.json["data"]]
    assert thread["comments"][0]["body"] == COMMENT["body"]
    assert thread["comments"][0]["created_at"].endswith("Z")
    assert thread["author"] == "초보"
    assert thread["title"] == "나이트 전개"
    assert thread["tags"] == ["knight", "오프닝"]
    assert thread["fen"] is None and thread["played_move_uci"] is None
    assert thread["is_sample"] is False and thread["has_analysis"] is False
    assert indexed == [{**thread, "comments": []}, thread]


@pytest.mark.parametrize("move", [None, "g1f3"])
def test_starting_position_is_preserved_with_or_without_a_move(client, move):
    response = client.post(
        "/api/posts", json={**QUESTION, "fen": FEN, "played_move_uci": move}
    )
    assert response.status_code == 201
    post = client.get("/api/post/1").json["data"]
    assert post["fen"] == FEN and post["played_move_uci"] == move
    assert client.get("/api/post").json["data"]["items"][0]["has_position"] is True


@pytest.mark.parametrize(
    "values,code",
    [
        ({"author": "  "}, "INVALID_ARGUMENT"),
        ({"title": None}, "INVALID_ARGUMENT"),
        ({"body": []}, "INVALID_ARGUMENT"),
        ({"tags": ["오프닝", " "]}, "INVALID_ARGUMENT"),
        ({"tags": "태그"}, "INVALID_ARGUMENT"),
        ({"is_sample": True}, "INVALID_ARGUMENT"),
        ({"reindex": False}, "INVALID_ARGUMENT"),
        ({"fen": "bad"}, "INVALID_FEN"),
        ({"played_move_uci": "g1f3"}, "INVALID_FEN"),
        ({"fen": FEN, "played_move_uci": "g1g4"}, "ILLEGAL_MOVE"),
    ],
)
def test_invalid_posts_are_never_saved_or_indexed(app, client, values, code):
    calls = []
    app.config["INDEX_POST"] = calls.append
    response = client.post("/api/posts", json={**QUESTION, **values})
    assert response.status_code == 400
    assert response.json["error"]["code"] == code
    assert response.json["error"]["field"] in values or code == "INVALID_FEN"
    assert client.get("/api/post").json["data"]["items"] == []
    assert calls == []


def test_missing_parent_and_malformed_comments_return_json_errors(client):
    missing = client.post("/api/posts/1/comments", json=COMMENT)
    assert missing.status_code == 404
    assert missing.json["error"]["code"] == "POST_NOT_FOUND"
    client.post("/api/posts", json=QUESTION)
    for payload in ([], {}, {"author": "초보"}, {**COMMENT, "body": " "}):
        response = client.post("/api/posts/1/comments", json=payload)
        assert response.status_code == 400
        assert response.json["error"]["code"] == "INVALID_ARGUMENT"
    assert client.get("/api/post/1").json["data"]["comments"] == []


def test_malformed_http_requests_have_the_api_envelope(client):
    response = client.post("/api/posts", data="{", content_type="application/json")
    assert response.status_code == 400 and response.json["success"] is False
    response = client.post("/api/posts", data="question")
    assert response.status_code == 415 and response.json["data"] is None
    response = client.get("/api/posts")
    assert response.status_code == 405 and "POST" in response.headers["Allow"]
    assert response.json["error"]["message"]


def test_failed_reindex_does_not_report_a_committed_post_as_failed(app, client, caplog):
    def fail(post_id):
        raise RuntimeError("index unavailable")

    app.config["INDEX_POST"] = fail
    response = client.post("/api/posts", json=QUESTION)
    assert response.status_code == 201
    assert client.get("/api/post/1").status_code == 200
    assert "Could not update the index" in caplog.text


def test_sample_data_can_be_indexed_in_bulk_later(app):
    indexed = []
    app.config["INDEX_POST"] = indexed.append
    with app.app_context():
        post_id = create_post(**QUESTION, is_sample=True, reindex=False)
        create_comment(post_id, **COMMENT, reindex=False)
        assert get_post(post_id)["is_sample"] is True
        assert get_db().execute("SELECT count(*) FROM comments").fetchone()[0] == 1
    assert indexed == []
