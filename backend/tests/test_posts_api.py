def make_post(client, **overrides):
    payload = {
        "title": "프로세스와 스레드 차이",
        "body": "문맥 교환 비용이 왜 다른가요?",
        "author": "student01",
        "tags": ["OS", "thread"],
        **overrides,
    }
    res = client.post("/api/posts", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_create_and_get_post(client):
    created = make_post(client)

    res = client.get(f"/api/posts/{created['id']}")

    assert res.status_code == 200
    post = res.json()
    assert post["title"] == "프로세스와 스레드 차이"
    assert post["tags"] == ["OS", "thread"]
    assert post["comments"] == []


def test_list_posts_shows_newest_first_with_comment_count(client):
    first = make_post(client, title="첫 글")
    second = make_post(client, title="둘째 글")
    client.post(f"/api/posts/{first['id']}/comments", json={"author": "a", "body": "댓글"})

    posts = client.get("/api/posts").json()

    assert [p["id"] for p in posts] == [second["id"], first["id"]]
    assert posts[1]["comment_count"] == 1
    assert set(posts[0]) == {"id", "title", "author", "tags", "created_at", "comment_count"}


def test_tags_are_normalized_and_shared_between_posts(client):
    a = make_post(client, tags=[" #RAG ", "rag", "", "embedding"])
    b = make_post(client, tags=["RAG"])

    assert a["tags"] == ["RAG", "embedding"]
    assert b["tags"] == ["RAG"]


def test_add_comment(client):
    post = make_post(client)

    res = client.post(
        f"/api/posts/{post['id']}/comments", json={"author": "student02", "body": "TLB 때문입니다."}
    )

    assert res.status_code == 201
    comments = client.get(f"/api/posts/{post['id']}").json()["comments"]
    assert [c["body"] for c in comments] == ["TLB 때문입니다."]


def test_missing_post_returns_404(client):
    assert client.get("/api/posts/999").status_code == 404
    res = client.post("/api/posts/999/comments", json={"author": "a", "body": "b"})
    assert res.status_code == 404


def test_blank_fields_are_rejected(client):
    res = client.post("/api/posts", json={"title": "  ", "body": "본문", "author": "a"})
    assert res.status_code == 422
