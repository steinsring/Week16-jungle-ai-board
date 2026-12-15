"""Run the five assignment questions and the API, MCP and Agent integration checks."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from agent import MAX_TOOL_CALLS, Run
from app import create_app
from database import connect_database
from models import Models
from seed import seed_posts
from services import create_services


QUESTIONS = [
    ("프로세스와 스레드의 문맥 교환 비용은 왜 달라요?", "프로세스와 스레드의 문맥 교환 비용"),
    ("격자 최단거리에서 BFS를 쓰는 이유는?", "격자 최단거리에서 BFS를 쓰는 이유"),
    ("RAG 청크 크기와 중첩을 어떻게 정하나요?", "RAG 청크 크기와 중첩을 정하는 방법"),
    ("ETag와 If-None-Match는 어떤 관계예요?", "ETag와 조건부 HTTP 요청"),
    ("금성 대기권의 황산 구름은 어떤 과정으로 형성되나요?", None),
]
DRAFT = "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다. 이 질문을 게시판에 올려도 될까요?"


def call_api(client, path, data=None, status=200):
    response = client.get(path) if data is None else client.post(path, json=data)
    if response.status_code != status:
        raise AssertionError(f"{path}: HTTP {response.status_code} {response.get_data(as_text=True)}")
    return response.get_json()


def verify_mcp(post_id):
    def rpc(identifier, method, params):
        return {"jsonrpc": "2.0", "id": identifier, "method": method, "params": params}

    def call(identifier, name, arguments):
        return rpc(identifier, "tools/call", {"name": name, "arguments": arguments})

    messages = [
        rpc(1, "initialize", {
            "protocolVersion": "2025-11-25", "capabilities": {},
            "clientInfo": {"name": "week17-verification", "version": "1.0.0"},
        }),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        rpc(2, "tools/list", {}),
        call(3, "search_posts", {"keyword": "문맥 교환", "tag": "운영체제", "date_from": "2020-01-01"}),
        call(4, "get_post", {"post_id": post_id}),
        call(5, "summarize_thread", {"post_id": post_id}),
        call(6, "suggest_tags", {"body": DRAFT}),
        call(7, "detect_duplicate", {"body": DRAFT}),
        call(8, "create_post_draft", {"body": DRAFT}),
        call(9, "get_post", {"post_id": 123}),
        call(10, "get_post", {"post_id": "000000000000000000000000"}),
        call(11, "resolve_songs", {"name": "그라데이션"}),
        call(12, "resolve_songs", {"name": 123}),
        call(13, "resolve_songs", {"name": "등록하지 않은 검증용 곡"}),
        call(14, "get_score_bars", {"song": "그라데이션", "part": "drums", "start_bar": 1, "length": 9}),
        call(15, "inspect_score_part", {"song": "그라데이션", "part": "drums"}),
    ]
    completed = subprocess.run(
        [sys.executable, "mcp_server.py"], check=True, capture_output=True,
        input="".join(json.dumps(message) + "\n" for message in messages), text=True, timeout=120,
    )
    replies = {row["id"]: row["result"] for row in map(json.loads, completed.stdout.splitlines())}
    assert replies[1]["protocolVersion"] == "2025-11-25"
    tools = [tool["name"] for tool in replies[2]["tools"]]
    assert len(tools) == len(set(tools))
    assert {"search_posts", "get_post", "summarize_thread", "suggest_tags", "detect_duplicate",
            "create_post_draft", "rag_ask", "resolve_songs", "search_song_text",
            "search_song_lyrics", "search_score_difficulty", "search_score_section",
            "search_score_progression", "search_similar_progressions", "search_similar_rhythms", "inspect_score_part", "search_score_patterns", "get_score_bars",
            "get_drum_passage", "get_vocal_passage", "search_score_solo", "search_song_recommendations"}.issubset(tools)
    assert replies[3]["structuredContent"]["total"] >= 1
    assert replies[4]["structuredContent"]["id"] == post_id
    assert replies[5]["structuredContent"]["comment_count"] == 2
    assert "운영체제" in replies[6]["structuredContent"]["tags"]
    assert replies[7]["structuredContent"]["sources"]
    assert replies[8]["structuredContent"]["title"]
    for identifier, code in [(9, "invalid_input"), (10, "not_found"), (12, "invalid_input")]:
        assert replies[identifier]["isError"]
        assert json.loads(replies[identifier]["content"][0]["text"])["error"]["code"] == code
    found = replies[11]["structuredContent"]
    assert not replies[11]["isError"] and not found["insufficient"]
    assert [song["id"] for song in found["song_scores"]] == ["mcp-song-fixture"]
    missing = replies[13]["structuredContent"]
    assert not replies[13]["isError"] and missing["insufficient"] and not missing["song_scores"]
    assert replies[14]["isError"] and json.loads(replies[14]["content"][0]["text"])["error"]["code"] == "invalid_input"
    assert not replies[15]["isError"] and replies[15]["structuredContent"]["insufficient"]
    print("MCP stdio 초기화, 게시판·곡 도구 목록과 성공·입력 오류·검색 결과 없음 확인")


def verify():
    provider = "raon" if "--raon" in sys.argv else ("openai" if "--openai" in sys.argv else "local")
    if provider != "openai":
        os.environ["OPENAI_API_KEY"] = ""
    if provider != "raon":
        os.environ["RAON_API_KEY"] = ""
    if Models().mode != provider:
        raise SystemExit(f"--{provider} 실행에는 {provider.upper()}_API_KEY가 필요합니다.")
    with TemporaryDirectory(prefix=".verify-", dir=Path(__file__).resolve().parent) as directory:
        os.environ["SQLITE_PATH"] = str(Path(directory) / "verify.sqlite3")
        database = connect_database()
        app = create_app()
        with app.test_client() as client:
            assert call_api(client, "/api/posts") == []
            assert seed_posts(database) == 32
            assert seed_posts(database) == 0
            posts = call_api(client, "/api/posts")
            assert len(posts) == 32
            context_post = next(post for post in posts if post["title"] == QUESTIONS[0][1])
            moderation_post = next(post for post in posts if post["title"].startswith("리뷰 댓글"))
            for path, marker in [("/", "새 대화"), ("/chat", "새 대화"),
                                 ("/board", "게시글"), ("/assistant", "게시판에 질문"),
                                 ("/posts/new", "AI로 점검"),
                                 (f"/posts/{context_post['id']}", "AI 요약")]:
                html = client.get(path)
                assert html.status_code == 200 and marker in html.get_data(as_text=True)
                assert all(item not in html.get_data(as_text=True)
                           for item in ("곡 라이브러리", "음악 탐색", "보관함", "data-like"))
            for old in ("/songs", "/songs?saved=1"):
                response = client.get(old)
                assert response.status_code == 302 and response.location == "/chat"
            turn = {"question": "첫 질문", "answer": "답변", "songs": ["1"]}
            for context in (None, [turn] * 3, [{"question": "누락"}], [dict(turn, songs=["1"] * 9)]):
                call_api(client, "/api/songs/ask", {"question": "그럼 보컬은?", "context": context}, 400)
            for index, (question, expected) in enumerate(QUESTIONS, start=1):
                result = call_api(client, "/api/rag/ask", {"question": question})
                sources = result["sources"]
                if expected:
                    assert not result["insufficient"] and any(source["title"] == expected for source in sources), result
                    assert all(source["id"] in result["answer"] for source in sources)
                else:
                    assert result["insufficient"] and not sources, result
                print(f"Q{index} [{result['mode']}] {question}")
                print(result["answer"])
                print("출처", [(source["id"], source["title"]) for source in sources])
            with database.connection() as connection:
                index_rows = connection.execute("SELECT chunks FROM rag_index").fetchall()
            assert len(index_rows) == 32
            assert any(len(json.loads(row["chunks"])) > 1 for row in index_rows)

            review = call_api(client, "/api/agent/run", {"request": "이 질문을 올려도 될까요?", "draft": {"body": DRAFT}})
            assert review["intent"] == "duplicate" and review["recommended_title"] and review["recommended_tags"], review
            assert review["used_tools"] == ["detect_duplicate", "get_post", "suggest_tags", "create_post_draft"], review
            assert any(source["id"] == context_post["id"] for source in review["sources"])
            with database.connection() as connection:
                run_row = connection.execute("SELECT intent FROM agent_runs WHERE id = ?", (review["run_id"],)).fetchone()
                call_count = connection.execute(
                    "SELECT count(*) FROM tool_calls WHERE run_id = ?", (review["run_id"],),
                ).fetchone()[0]
            assert run_row["intent"] == "duplicate"
            assert call_count == len(review["steps"])
            print(f"통합 시나리오 [{review['duplicate_level']}] {review['recommended_title']}")
            print(review["recommendation"], review["recommended_tags"], review["used_tools"])

            for intent, request, post_id in [
                ("board_qa", "프로세스와 스레드의 차이를 설명한 글을 찾아줘", None),
                ("writing", "제목과 태그를 추천해 줘. TCP 재전송이 헷갈려.", None),
                ("summary", "댓글 흐름을 요약해 줘.", context_post["id"]),
                ("moderation", "논쟁이 심한 댓글이 있는지 봐 줘.", moderation_post["id"]),
                ("weekly_report", "이번 주 많이 나온 주제를 알려 줘.", None),
            ]:
                payload = {"request": request}
                if post_id:
                    payload["post_id"] = post_id
                result = call_api(client, "/api/agent/run", payload)
                assert result["intent"] == intent and result["used_tools"] and not result["errors"], result
            chat_html = client.get("/chat").get_data(as_text=True)
            assert 'data-rag-url="/api/chat"' in chat_html and "data-task" not in chat_html
            assert "자동 선택" not in chat_html and "음악 · 게시판" not in chat_html
            greeting = call_api(client, "/api/chat", {"question": "안녕!"})
            assert greeting["kind"] == "conversation" and not greeting["used_tools"]
            for task, question, post_id in [
                ("board_qa", "프로세스와 스레드의 차이를 설명한 글을 찾아줘", None),
                ("duplicate", "프로세스와 스레드 차이가 헷갈립니다. 글을 올려도 될까요?", None),
                ("writing", "댓글 저장 API 설계에 대한 제목과 태그를 추천해줘", None),
                ("summary", "댓글을 정리해줘", context_post["id"]),
                ("moderation", "논쟁이 심한 댓글이 있나?", moderation_post["id"]),
                ("weekly_report", "이번 주 많이 나온 주제", None),
            ]:
                result = call_api(client, "/api/chat", {"question": question, "post_id": post_id})
                assert result["kind"] == "board" and result["intent"] == task and result["used_tools"]
                assert not result["errors"], result["errors"]
                if post_id:
                    assert result["sources"][0]["id"] == post_id
                if task in ("writing", "duplicate"):
                    assert result["draft_body"] in question and result["recommended_title"]
            call_api(client, "/api/chat", {"question":"요약", "post_id":"bad"}, 400)
            call_api(client, "/api/chat", {"question":"기타", "task":"invalid"}, 400)
            print("채팅에서 인사와 게시판 요청 6종, 잘못된 게시글 ID와 작업 유형 검증")
            missing = call_api(client, "/api/agent/run", {
                "request": "댓글 요약해 줘.", "post_id": "000000000000000000000000",
            })
            assert missing["errors"] and missing["errors"][0] in missing["answer"]
            print("Agent 6개 유형, 도구 실패 답변과 SQLite 실행 로그 확인")

            created = call_api(client, "/api/posts", {
                "title": review["recommended_title"], "body": DRAFT,
                "author": "검증 작성자", "tags": review["recommended_tags"],
            }, status=201)
            assert len(call_api(client, "/api/posts")) == 33
            comment = call_api(client, f"/api/posts/{created['id']}/comments", {
                "author": "검증 작성자",
                "body": "검증전용별무리 문장은 댓글에만 있어서 검색 색인이 갱신돼야 찾을 수 있습니다.",
            }, status=201)
            assert call_api(client, f"/api/posts/{created['id']}")["comments"] == [comment]
            if provider == "local":
                result = call_api(client, "/api/rag/ask", {"question": "검증전용별무리"})
                assert result["sources"][0]["id"] == created["id"], result
            print("추천 적용 후 저장 및 댓글 저장 확인")
            if provider == "local":
                print("다음 질문에서 댓글 검색 인덱스 갱신 확인")

        with database.connection() as connection:
            connection.execute("""INSERT INTO songs (id, title, artist, description, summary, lyrics,
                modified_at, source_path, import_digest) VALUES (?, ?, ?, '', '', '[]', '', '', '')""",
                ("mcp-song-fixture", "그라데이션", "10CM"))
        with app.test_client() as client:
            for path in ("/", "/chat"):
                html = client.get(path).get_data(as_text=True)
                assert "mcp-song-fixture" not in html and "first-song" not in html
                assert 'class="listening" hidden' in html
            detail = client.get("/songs/mcp-song-fixture").get_data(as_text=True)
            assert "10CM 〈그라데이션〉" in detail and "이 곡에 질문" in detail
        verify_mcp(context_post["id"])
        _, _, tools, _ = create_services(database)
        run = Run(tools, "guard-check")
        for limit in range(1, MAX_TOOL_CALLS + 1):
            assert run.call("search_posts", limit=limit)
        assert run.call("search_posts", limit=MAX_TOOL_CALLS + 1) is None and len(run.steps) == MAX_TOOL_CALLS
        run = Run(tools, "repeat-check")
        assert run.call("search_posts", limit=1)
        assert run.call("search_posts", limit=1) is None and len(run.steps) == 1
        print("최대 6회 호출과 동일 도구·인자 반복 방지 확인")


if __name__ == "__main__":
    verify()
