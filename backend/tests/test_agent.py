"""Agent 테스트. LLM은 각본대로 답하는 가짜를 쓰고, tool은 진짜 MCP 서버(in-memory)와 테스트 DB를 쓴다."""

import asyncio
import json
import re
from datetime import date, datetime, timedelta
from contextlib import aclosing
from typing import Any

import pytest
from mcp import Client
from langchain_core.messages import AIMessage
from sqlalchemy import select

from app import agent, mcp_server
from app.agent import (
    LIMIT_NOTE_ROUNDS,
    LIMIT_NOTE_TOOL_CALLS,
    MAX_CALLS_PER_TOOL,
    MAX_ROUNDS,
    MAX_TOOL_CALLS,
    Classification,
    DraftCheck,
    RelatedPost,
    run_agent,
)
from app.config import settings
from app.db import SessionLocal
from app.models import AgentRun, Chunk, Post, ToolCall

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class _Runnable:
    def __init__(self, fn):
        self.fn = fn

    async def ainvoke(self, messages):
        return self.fn(messages)


class ScriptedChat:
    """각본대로 답하는 LLM. decide 단계마다 decisions에서 하나씩 꺼낸다. 받은 요청을 기록한다."""

    def __init__(
        self, decisions=(), classification=None, draft_check=None, final_text="최종 답변", fail_final=False,
        finish_reasons=None,
    ):
        self.finish_reasons = list(finish_reasons or [])  # 최종 답변마다 꺼내 쓴다. 비면 "stop"
        self.decisions = list(decisions)
        self.classification = classification
        self.draft_check = draft_check
        self.final_text = final_text
        self.fail_final = fail_final
        self.binds: list[tuple[list[str], Any]] = []  # (넘긴 tool 이름, tool_choice)
        self.decide_messages: list[list] = []
        self.final_messages = None
        self.draft_check_calls = 0

    def bind_tools(self, tools, tool_choice=None):
        self.binds.append(([t["function"]["name"] for t in tools], tool_choice))
        return _Runnable(self._decide)

    def _decide(self, messages):
        self.decide_messages.append(messages)
        if not self.decisions:
            return AIMessage(content="충분합니다")
        return self.decisions.pop(0)

    def with_structured_output(self, schema, **kwargs):
        if schema is Classification:
            def classify(messages):
                if self.classification is None:
                    raise AssertionError("요청에 유형이 지정되면 분류 LLM을 부르지 않아야 한다")
                return self.classification
            return _Runnable(classify)
        assert schema is DraftCheck
        def check(messages):  # draft_check가 목록이면 부를 때마다 하나씩 꺼낸다(짧은 설명 뒤 재시도 같은 경우)
            self.draft_check_calls += 1
            value = self.draft_check.pop(0) if isinstance(self.draft_check, list) else self.draft_check
            if isinstance(value, Exception):
                raise value
            return self._final(messages, value)
        return _Runnable(check)

    async def ainvoke(self, messages):
        # final_text가 목록이면 부를 때마다 하나씩 꺼낸다(빈 답 뒤 재시도 같은 경우)
        value = self.final_text.pop(0) if isinstance(self.final_text, list) else self.final_text
        finish = self.finish_reasons.pop(0) if self.finish_reasons else "stop"
        return AIMessage(content=self._final(messages, value), response_metadata={"finish_reason": finish})

    def _final(self, messages, value):
        self.final_messages = messages
        if self.fail_final:
            raise RuntimeError("length limit was reached")
        return value


def calls(*pairs: tuple[str, dict]) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": n, "args": a, "id": f"call{i}"} for i, (n, a) in enumerate(pairs)])


def add_post(title: str = "문맥 교환 비용", body: str = "TLB가 비워진다", indexed: bool = False) -> int:
    with SessionLocal() as db:
        post = Post(title=title, body=body, author="tester")
        db.add(post)
        db.flush()
        if indexed:  # conftest의 가짜 embedding은 모든 글을 축 0 벡터로 만든다
            db.add(Chunk(post_id=post.id, seq=0, text=f"제목: {title}", embedding=[1.0] + [0.0] * (settings.embedding_dimensions - 1)))
        db.commit()
        return post.id


async def run(request: str, chat: ScriptedChat, request_type: str | None = None) -> list[dict]:
    return [e async for e in run_agent(request, request_type=request_type, chat=chat)]


def final(events: list[dict]) -> dict:
    assert events[-1]["type"] == "final", events[-1]
    return events[-1]["result"]


def stored_run(run_id: int) -> tuple[AgentRun, list[ToolCall]]:
    with SessionLocal() as db:
        r = db.get(AgentRun, run_id)
        logs = list(db.scalars(select(ToolCall).where(ToolCall.run_id == run_id).order_by(ToolCall.id)))
        db.expunge_all()
        return r, logs


# ---------- 분류와 기본 흐름 ----------


async def test_screen_type_skips_classifier_and_first_round_forces_a_tool(client):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))], final_text=f"댓글 흐름 요약 [#{post_id}]")

    events = await run(f"#{post_id} 댓글 흐름을 정리해줘", chat, request_type="comment_summary")

    types = [e["type"] for e in events]
    assert types == ["started", "classified", "decided", "tool_started", "tool_finished", "decided", "final"]
    assert events[1] | {"elapsed_ms": 0} == events[1] | {
        "request_type": "comment_summary", "handled_as": "comment_summary", "by": "screen", "tools": ["summarize_thread", "get_post", "search_posts"], "elapsed_ms": 0,
    }
    # 첫 라운드만 tool 호출을 강제하고, 이 유형의 tool만 넘긴다
    tools = ["summarize_thread", "get_post", "search_posts"]
    assert chat.binds == [(tools, "required"), (tools, None)]
    assert events[4]["ok"] and events[4]["summary"].startswith(f"#{post_id} 문맥 교환 비용")

    result = final(events)
    assert result["answer"] == f"댓글 흐름 요약 [#{post_id}]"
    assert result["references"] == [{"post_id": post_id, "title": "문맥 교환 비용"}]
    assert result["tools_used"] == [{"tool": "get_post", "calls": 1, "failed": 0}]
    assert result["failures"] == [] and result["notes"] == [] and result["rounds"] == 2

    saved, logs = stored_run(events[0]["run_id"])
    assert (saved.status, saved.request_type, saved.final_answer) == ("completed", "comment_summary", result["answer"])
    assert [s["type"] for s in saved.steps] == types and saved.result == result and saved.finished_at
    assert [(log.tool_name, log.input) for log in logs] == [("get_post", {"post_id": post_id})]  # MCP 로그가 실행과 묶인다


async def test_llm_classifies_free_requests(client):
    chat = ScriptedChat(
        [calls(("search_posts", {"since": "2026-12-08"}))],
        classification=Classification(request_type="weekly_report", reason="기간 동향을 묻는다"),
    )

    events = await run("이번 주 많이 나온 주제 알려줘", chat)

    assert events[1]["by"] == "llm" and events[1]["handled_as"] == "weekly_report"
    assert chat.binds[0][0] == ["tag_stats", "search_posts", "get_post"]
    saved, _ = stored_run(events[0]["run_id"])
    assert saved.request_type == "weekly_report"


@pytest.mark.parametrize("classification", [Classification(request_type="other", reason="모르겠다"), None])
async def test_other_or_failed_classification_is_handled_as_board_question(client, monkeypatch, classification):
    chat = ScriptedChat([calls(("rag_search", {"question": "안녕"}))], classification=classification)
    if classification is None:  # 분류 LLM 호출이 실패하는 경우
        def broken(schema, **kwargs):
            async def fail(messages):
                raise RuntimeError("timeout")
            return type("R", (), {"ainvoke": staticmethod(fail)})()
        monkeypatch.setattr(chat, "with_structured_output", broken)

    events = await run("안녕? 너는 뭘 할 수 있어?", chat)

    assert events[1]["request_type"] == "other" and events[1]["handled_as"] == "board_question"
    assert "rag_search" in chat.binds[0][0] and chat.binds[0][1] == "required"
    assert final(events)["notes"] == ["어느 유형에도 맞지 않아 게시판 질문으로 처리했습니다."]


# ---------- 반복 방지와 한도 ----------


async def test_same_tool_with_same_args_is_blocked(client):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id})), calls(("get_post", {"post_id": post_id}))])

    events = await run("요약", chat, request_type="comment_summary")

    [blocked] = [e for e in events if e["type"] == "blocked"]
    assert blocked["name"] == "get_post" and "이미 같은 인자로" in blocked["reason"]
    # 막힌 호출에도 LLM에게 tool 결과로 이유를 돌려준다
    tool_messages = [m for m in chat.decide_messages[-1] if m.type == "tool"]
    assert tool_messages[-1].content.startswith("[blocked] 이미 같은 인자로")
    result = final(events)
    assert result["tools_used"] == [{"tool": "get_post", "calls": 1, "failed": 0}]
    assert result["blocked"] == [{"tool": "get_post", "reason": blocked["reason"]}]
    _, logs = stored_run(events[0]["run_id"])
    assert len(logs) == 1  # 막힌 호출은 MCP까지 가지 않는다


async def test_tool_is_removed_after_its_call_limit(client):
    ids = [add_post(f"글 {i}") for i in range(MAX_CALLS_PER_TOOL + 1)]
    chat = ScriptedChat([calls(("get_post", {"post_id": i})) for i in ids])

    events = await run("요약", chat, request_type="comment_summary")

    assert [len([n for n in names if n == "get_post"]) for names, _ in chat.binds] == [1, 1, 1, 0, 0]
    [blocked] = [e for e in events if e["type"] == "blocked"]
    assert f"{MAX_CALLS_PER_TOOL}번까지만" in blocked["reason"]  # 목록에서 뺐는데도 부르면 막는다
    assert final(events)["tools_used"] == [{"tool": "get_post", "calls": MAX_CALLS_PER_TOOL, "failed": 0}]


async def test_round_limit_forces_final_answer_with_note(client):
    post_id = add_post()
    script = [calls(("get_post", {"post_id": post_id}))] + [calls(("search_posts", {"keyword": f"k{i}"})) for i in range(MAX_ROUNDS)]
    chat = ScriptedChat(script)

    events = await run("요약", chat, request_type="comment_summary")

    assert [e for e in events if e["type"] == "limit"][0]["message"] == LIMIT_NOTE_ROUNDS
    result = final(events)
    assert result["rounds"] == MAX_ROUNDS and LIMIT_NOTE_ROUNDS in result["notes"]
    assert len(chat.binds) == MAX_ROUNDS  # 한도에 닿은 뒤에는 LLM에게 tool을 고르게 하지 않는다


async def test_total_tool_call_limit(client):
    draft = {"title": "초안", "body": "본문"}
    many = (
        [("get_post", {"post_id": i}) for i in (1, 2, 3)]
        + [("search_posts", {"keyword": k}) for k in "abc"]
        + [("detect_duplicate", {**draft, "limit": n}) for n in (1, 2, 3)]
        + [("suggest_tags", {**draft, "limit": n}) for n in (1, 2, 3)]
    )
    chat = ScriptedChat([calls(*many)])

    events = await run("점검", chat, request_type="duplicate_check")

    blocked = [e for e in events if e["type"] == "blocked"]
    assert len(blocked) == len(many) - MAX_TOOL_CALLS and all(f"모두 {MAX_TOOL_CALLS}번까지만" in b["reason"] for b in blocked)
    result = final(events)
    assert sum(t["calls"] for t in result["tools_used"]) == MAX_TOOL_CALLS
    assert LIMIT_NOTE_TOOL_CALLS in result["notes"]


async def test_tool_outside_request_type_is_blocked(client):
    chat = ScriptedChat([calls(("detect_duplicate", {"title": "a", "body": "b"}))])

    events = await run("요약", chat, request_type="comment_summary")

    assert "쓸 수 없다" in [e for e in events if e["type"] == "blocked"][0]["reason"]


# ---------- 실패 반영과 최종 답변 ----------


async def test_tool_failure_is_listed_and_given_to_final_llm(client):
    chat = ScriptedChat([calls(("get_post", {"post_id": 999}))])

    events = await run("999번 글 요약", chat, request_type="comment_summary")

    finished = [e for e in events if e["type"] == "tool_finished"][0]
    assert not finished["ok"] and "[not_found]" in finished["error"]
    result = final(events)
    assert result["failures"] == [{"tool": "get_post", "error": finished["error"]}]
    assert result["tools_used"] == [{"tool": "get_post", "calls": 1, "failed": 1}]
    final_prompt = chat.final_messages[-1].content
    assert "실패: " in final_prompt and "[not_found]" in final_prompt


async def test_draft_check_keeps_only_posts_seen_in_tool_results(client):
    real = add_post("문맥 교환 비용이 궁금합니다", indexed=True)
    check = DraftCheck(
        duplicate_reason=f"[#{real}]과 유사도 0.9로 같은 질문이다",
        duplicate_level="high",
        related_posts=[
            RelatedPost(post_id=real, title="LLM이 바꾼 제목", reason="같은 질문"),
            RelatedPost(post_id=999, title="지어낸 글", reason="없는 글"),
        ],
        suggestion_reason=f"[#{real}]의 댓글에 이미 답이 있다",
        comment_post_id=999,
        improved_title="문맥 교환의 간접 비용은?",
        recommended_tags=["#OS", "OS", " 문맥교환 "],
        answer="기존 글에 댓글을 다세요",
    )
    chat = ScriptedChat([calls(("detect_duplicate", {"title": "문맥 교환", "body": "비용"}))], draft_check=check)

    events = await run("점검해줘", chat, request_type="duplicate_check")

    result = final(events)
    dc = result["draft_check"]
    assert [(p["post_id"], p["title"]) for p in dc["related_posts"]] == [(real, "문맥 교환 비용이 궁금합니다")]
    assert (dc["suggestion"], dc["comment_post_id"]) == ("new_post", None)  # 지어낸 글에는 댓글을 권하지 않는다
    assert dc["recommended_tags"] == ["OS", "문맥교환"]
    assert result["answer"] == "기존 글에 댓글을 다세요"


async def test_comment_suggestion_follows_comment_target(client):
    real = add_post(indexed=True)
    check = DraftCheck(
        duplicate_reason=f"[#{real}]과 유사도 0.9로 같은 질문이다", duplicate_level="high", related_posts=[],
        suggestion_reason=f"[#{real}]의 댓글에 이미 답이 있다", comment_post_id=real, improved_title="t", recommended_tags=[], answer=f"[#{real}]에 댓글을 다세요",
    )
    chat = ScriptedChat([calls(("detect_duplicate", {"title": "문맥 교환", "body": "비용"}))], draft_check=check)

    dc = final(await run("점검해줘", chat, request_type="duplicate_check"))["draft_check"]

    assert (dc["suggestion"], dc["comment_post_id"]) == ("comment", real)


async def test_empty_final_answer_is_retried(client):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))], final_text=["", "두 번째에 나온 답"])

    result = final(await run("요약", chat, request_type="comment_summary"))

    assert (result["status"], result["answer"]) == ("completed", "두 번째에 나온 답")


async def test_truncated_answer_is_retried(client):
    post_id = add_post()
    chat = ScriptedChat(
        [calls(("get_post", {"post_id": post_id}))], final_text=["잘린 답", "완전한 답"], finish_reasons=["length", "stop"]
    )

    result = final(await run("요약", chat, request_type="comment_summary"))

    assert (result["status"], result["answer"], result["notes"]) == ("completed", "완전한 답", [])


async def test_answer_still_truncated_is_shown_with_note(client):
    post_id = add_post()
    chat = ScriptedChat(
        [calls(("get_post", {"post_id": post_id}))], final_text=["잘린 답 1", "잘린 답 2"], finish_reasons=["length", "length"]
    )

    result = final(await run("요약", chat, request_type="comment_summary"))

    assert (result["status"], result["answer"]) == ("completed", "잘린 답 2")
    assert agent.TRUNCATED_NOTE in result["notes"]


async def test_answer_that_stays_empty_is_a_failure_not_a_blank(client):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))], final_text="")

    events = await run("요약", chat, request_type="comment_summary")

    result = final(events)
    assert result["status"] == "failed" and "EmptyAnswer" in result["answer"]
    saved, _ = stored_run(events[0]["run_id"])
    assert saved.status == "failed" and saved.final_answer


async def test_final_llm_failure_still_reports_tools(client):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))], fail_final=True)

    events = await run("요약", chat, request_type="comment_summary")

    result = final(events)
    assert result["status"] == "failed" and "최종 답변을 만들지 못했습니다" in result["answer"]
    assert result["tools_used"] == [{"tool": "get_post", "calls": 1, "failed": 0}]
    saved, _ = stored_run(events[0]["run_id"])
    assert saved.status == "failed"


# ---------- API ----------


def sse_events(response) -> list[dict]:
    return [json.loads(line.removeprefix("data: ")) for line in response.iter_lines() if line.startswith("data: ")]


def test_run_api_streams_events_and_saves_run(client, monkeypatch):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))], final_text=f"요약 [#{post_id}]")
    requested_efforts = []

    def fake_get_chat_model(reasoning_effort=None):
        requested_efforts.append(reasoning_effort)
        return chat

    monkeypatch.setattr(agent, "get_chat_model", fake_get_chat_model)

    with client.stream("POST", "/api/agent/run", json={"request": "요약해줘", "request_type": "comment_summary"}) as res:
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        events = sse_events(res)

    assert events[0]["type"] == "started" and events[-1]["type"] == "final"
    stored = client.get(f"/api/agent/runs/{events[0]['run_id']}").json()
    assert stored["status"] == "completed" and stored["request_type"] == "comment_summary"
    assert [s["type"] for s in stored["steps"]] == [e["type"] for e in events]
    assert [c["tool_name"] for c in stored["tool_calls"]] == ["get_post"]
    assert stored["result"]["answer"] == f"요약 [#{post_id}]"
    # 분류와 tool 선택은 기본 강도, 최종 답변은 낮은 추론 강도로 만든 모델을 쓴다
    assert sorted(requested_efforts, key=str) == sorted([None, settings.agent_final_reasoning_effort], key=str)


@pytest.mark.parametrize(
    "body",
    [
        {"request": "   "},
        {"request": "요약", "request_type": "unknown"},
        {"request": "점검", "request_type": "duplicate_check", "draft": {"title": "", "body": "   "}},
    ],
)
def test_run_api_validates_request(client, body):
    assert client.post("/api/agent/run", json=body).status_code == 422


def test_missing_run_is_404(client):
    assert client.get("/api/agent/runs/999").status_code == 404


def test_post_mentions_become_citations_only_for_seen_posts():
    seen = {23: "문맥 교환", 5: "DP"}
    text = "post 23에 댓글을 다세요. post_id 23과 글 5번, 게시글 #23 참고. post 999는 없다. [#23]은 그대로. 2023년"
    assert agent.link_post_mentions(text, seen) == (
        "[#23]에 댓글을 다세요. [#23]과 [#5], [#23] 참고. post 999는 없다. [#23]은 그대로. 2023년"
    )
    # 프롬프트의 형식 설명을 글자 그대로 따라 쓴 경우
    assert agent.link_post_mentions("[#글 23] 제목, [#글ID] 5 제목, [#글번호 5]", seen) == "[#23] 제목, [#5] 제목, [#5]"


def test_unseen_cited_posts_are_removed_from_the_text():
    seen = {75: "RAG 답변 품질"}
    # 실제로 나온 답(T4): 지시의 예시 번호 [#32]를 글 번호처럼 썼다. 링크만 풀면 "#32"가 남아 독자를 속인다
    text = "[#32] “RAG 답변 품질은 어떻게 평가하나요?”([#75])에 댓글이 8개 있지만  \n논쟁은 없습니다."
    assert agent.link_post_mentions(text, seen) == (
        "“RAG 답변 품질은 어떻게 평가하나요?”([#75])에 댓글이 8개 있지만  \n논쟁은 없습니다."  # 줄바꿈용 공백 두 칸은 둔다
    )
    assert agent.link_post_mentions("관련 글은 [#75], [#999]입니다. 출처([#999])", seen) == "관련 글은 [#75]입니다. 출처"
    assert agent.link_post_mentions("post 999는 없다", seen) == "post 999는 없다"  # 인용 형식이 아니면 건드리지 않는다


def test_prompts_use_a_placeholder_not_a_real_looking_post_id():
    texts = [*agent.FINAL_GUIDES.values(), *(f.description or "" for f in DraftCheck.model_fields.values())]
    assert not any(re.search(r"\[#\d+\]", t) for t in texts)


def test_weekly_report_prompt_gives_the_last_seven_days():
    since, until = agent.recent_week()
    assert date.fromisoformat(until) - date.fromisoformat(since) == timedelta(days=6)
    assert until == datetime.now(agent.KST).date().isoformat()
    assert f"since={since}, until={until}" in agent.agent_system_prompt("weekly_report")
    assert "since=" not in agent.agent_system_prompt("board_question")


async def test_references_follow_citations_and_skip_unseen_posts(client):
    a, b, c = add_post("A 글"), add_post("B 글"), add_post("C 글")
    chat = ScriptedChat(
        [calls(("search_posts", {"limit": 20}))],
        final_text=f"주제 1 [#{c}], [#{a}] 그리고 [#{c}] 다시. 지어낸 [#999]",
    )

    result = final(await run("이번 주 주제", chat, request_type="weekly_report"))

    # 인용 순서대로, 중복 없이, tool 결과에 있는 글만. 인용하지 않은 B는 빠진다
    assert [r["post_id"] for r in result["references"]] == [c, a]
    assert result["references"][0]["title"] == "C 글"
    assert b not in [r["post_id"] for r in result["references"]]


async def test_references_fall_back_to_posts_read_with_get_post(client):
    post_id = add_post("읽은 글")
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))], final_text="인용 없는 요약")

    result = final(await run("요약", chat, request_type="comment_summary"))

    assert result["references"] == [{"post_id": post_id, "title": "읽은 글"}]


async def test_draft_check_references_include_related_and_comment_target(client):
    real = add_post("문맥 교환 비용이 궁금합니다", indexed=True)
    check = DraftCheck(
        duplicate_reason=f"[#{real}]과 유사도 0.9로 같은 질문이다", duplicate_level="high",
        related_posts=[RelatedPost(post_id=real, title="t", reason="같은 질문")],
        suggestion_reason=f"[#{real}]의 댓글에 이미 답이 있다", comment_post_id=real, improved_title="t", recommended_tags=[],
        answer="댓글을 다세요",
    )
    chat = ScriptedChat([calls(("detect_duplicate", {"title": "문맥 교환", "body": "비용"}))], draft_check=check)

    result = final(await run("점검", chat, request_type="duplicate_check"))

    assert result["references"] == [{"post_id": real, "title": "문맥 교환 비용이 궁금합니다"}]


# ---------- 연결이 끊긴 실행 ----------


async def test_run_cancelled_mid_tool_loop_is_recorded_as_cancelled(client):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))])
    events: list[dict] = []
    decided = asyncio.Event()

    async def consume():  # 라우터와 같이 aclosing으로 받는다
        async with aclosing(run_agent("댓글 정리", request_type="comment_summary", chat=chat)) as agent_events:
            async for event in agent_events:
                events.append(event)
                if event["type"] == "decided":
                    decided.set()
                    await asyncio.sleep(10)  # 다음 이벤트를 받기 전에 연결이 끊긴다

    task = asyncio.create_task(consume())
    await decided.wait()
    task.cancel()  # Starlette는 연결이 끊긴 응답 작업을 취소한다
    with pytest.raises(asyncio.CancelledError):
        await task

    saved, _ = stored_run(events[0]["run_id"])
    assert saved.status == "cancelled" and saved.finished_at
    assert [s["type"] for s in saved.steps] == ["started", "classified", "decided", "cancelled"]


async def test_generator_closed_at_yield_is_recorded_as_cancelled(client):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))])
    gen = run_agent("댓글 정리", request_type="comment_summary", chat=chat)
    started = await anext(gen)

    await gen.aclose()  # 응답이 이벤트를 보내는 사이에 끊기면 생성기가 닫힌다. 예외 없이 닫혀야 한다

    saved, _ = stored_run(started["run_id"])
    assert saved.status == "cancelled" and saved.finished_at
    assert saved.steps[-1]["type"] == "cancelled"


async def test_closing_after_final_keeps_completed_status(client):
    post_id = add_post()
    chat = ScriptedChat([calls(("get_post", {"post_id": post_id}))])
    gen = run_agent("댓글 정리", request_type="comment_summary", chat=chat)
    events = []
    async for event in gen:
        events.append(event)
        if event["type"] == "final":
            break  # 최종 답변을 받은 뒤 연결이 끊긴다
    await gen.aclose()

    saved, _ = stored_run(events[0]["run_id"])
    assert saved.status == "completed"
    assert saved.steps[-1]["type"] == "final"


# ---------- 초안 원문과 점검 설명 칸 ----------


def draft_check(reason: str, suggestion: str, post_id: int | None) -> DraftCheck:
    related = [RelatedPost(post_id=post_id, title="t", reason="같은 질문")] if post_id else []
    return DraftCheck(
        duplicate_reason=reason, duplicate_level="high", related_posts=related, suggestion_reason=suggestion,
        comment_post_id=post_id, improved_title="t", recommended_tags=[], answer="요약입니다",
    )


async def test_draft_tools_get_the_screen_draft_not_the_llm_paraphrase(client):
    draft = {"title": "", "body": "문맥 교환 비용이 헷갈립니다. 올려도 될까요?"}
    chat = ScriptedChat(
        [
            calls(("detect_duplicate", {"title": "LLM이 지은 제목", "body": "LLM이 바꾼 본문", "limit": 3})),
            calls(("suggest_tags", {"title": "또 지은 제목", "body": "구체적으로 궁금합니다"})),
            calls(("detect_duplicate", {"title": "다른 제목", "body": "다른 본문", "limit": 3})),
        ]
    )

    events = [e async for e in run_agent("점검해줘", request_type="duplicate_check", chat=chat, draft=draft)]

    started = [(e["name"], e["args"]) for e in events if e["type"] == "tool_started"]
    assert started == [
        ("detect_duplicate", {**draft, "limit": 3}),  # limit처럼 초안이 아닌 인자는 LLM 값을 쓴다
        ("suggest_tags", draft),
    ]
    # 원문으로 바꾸고 나면 셋째 호출은 첫째와 같은 호출이라 막힌다
    assert [e["name"] for e in events if e["type"] == "blocked"] == ["detect_duplicate"]
    _, logs = stored_run(events[0]["run_id"])
    assert [log.input for log in logs] == [{**draft, "limit": 3}, draft]


async def test_without_screen_draft_the_draft_comes_from_request_text(client):
    chat = ScriptedChat([calls(("detect_duplicate", {"title": "LLM이 지은 제목", "body": "LLM이 옮긴 본문", "limit": 3}))])
    request = "이 초안을 점검해 줘.\n제목: 문맥 교환 비용\n본문:\n스레드 전환이 왜 싼지 궁금합니다."

    events = await run(request, chat, request_type="duplicate_check")

    [args] = [e["args"] for e in events if e["type"] == "tool_started"]
    assert args == {"title": "문맥 교환 비용", "body": "스레드 전환이 왜 싼지 궁금합니다.", "limit": 3}  # LLM 인자는 버린다


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        ("제목: 문맥 교환\n본문: 비용이 궁금합니다", {"title": "문맥 교환", "body": "비용이 궁금합니다"}),
        ("제목: (없음)\n태그: (없음)\n본문:\n초안 본문", {"title": "", "body": "초안 본문"}),  # "AI로 점검" 요청 모양
        ("제목과 태그를 추천해줘: 스레드 풀이 궁금합니다", {"title": "", "body": "제목과 태그를 추천해줘: 스레드 풀이 궁금합니다"}),
        ("본문:", {"title": "", "body": "본문:"}),  # 본문이 비면 요청 전체
    ],
)
def test_draft_from_request(request_text, expected):
    assert agent.draft_from_request(request_text) == expected


async def test_draft_tools_are_offered_without_title_and_body(client):
    async with Client(mcp_server.mcp) as c:
        specs = {t.name: agent.openai_tool(t) for t in (await c.list_tools()).tools}

    for name in agent.DRAFT_TOOLS:
        params = specs[name]["function"]["parameters"]
        assert not {"title", "body"} & set(params["properties"]) and not {"title", "body"} & set(params.get("required", []))
        assert "시스템이 넣으므로" in specs[name]["function"]["description"]
    assert "limit" in specs["detect_duplicate"]["function"]["parameters"]["properties"]
    assert "post_id" in specs["get_post"]["function"]["parameters"]["properties"]  # 다른 tool은 그대로


async def test_thin_draft_check_reasons_are_retried(client):
    real = add_post(indexed=True)
    good = draft_check(f"[#{real}]과 유사도 0.9로 같은 질문이다", f"[#{real}]의 댓글에 이미 답이 있다", real)
    chat = ScriptedChat(
        [calls(("detect_duplicate", {"title": "문맥 교환", "body": "비용"}))],
        draft_check=[draft_check("similar_posts", "새 글 금지", real), good],
    )

    dc = final(await run("점검해줘", chat, request_type="duplicate_check"))["draft_check"]

    assert chat.draft_check_calls == 2
    assert dc["duplicate_reason"] == f"[#{real}]과 유사도 0.9로 같은 질문이다"


async def test_reason_without_post_number_is_thin_only_when_posts_are_related(client):
    real = add_post(indexed=True)
    no_number = draft_check("유사한 기존 글이 이미 게시판에 있습니다", f"[#{real}]의 댓글에 이미 답이 있다", real)
    assert agent.thin_reasons(no_number) == ["duplicate_reason"]
    # 실제로 나온 표기(run 14): "글(23번)"도 글 번호를 든 것으로 본다
    numbered = draft_check(f"유사도가 가장 높은 글({real}번)은 주제·본문 모두 일치합니다.", f"#{real} 댓글에 이미 답이 달려 있어 댓글이 낫다", real)
    assert agent.thin_reasons(numbered) == []
    low = draft_check("게시판에 비슷한 글이 없다(최고 유사도 0.61)", "겹치는 글이 없어 새 글로 올리는 게 낫다", None)
    assert agent.thin_reasons(low) == []


async def test_thin_reasons_after_retry_are_kept(client):
    real = add_post(indexed=True)
    thin = draft_check("유사한 기존 글 있음", "새 글 금지", real)
    chat = ScriptedChat([calls(("detect_duplicate", {"title": "문맥 교환", "body": "비용"}))], draft_check=thin)

    result = final(await run("점검해줘", chat, request_type="duplicate_check"))

    assert chat.draft_check_calls == 2  # 한 번 다시 불렀다
    assert result["status"] == "completed" and result["draft_check"]["duplicate_reason"] == "유사한 기존 글 있음"


async def test_thin_check_is_kept_when_the_retry_fails(client):
    real = add_post(indexed=True)
    thin = draft_check("유사한 기존 글 있음", "새 글 금지", real)
    chat = ScriptedChat(
        [calls(("detect_duplicate", {"title": "문맥 교환", "body": "비용"}))],
        draft_check=[thin, RuntimeError("length limit was reached")],
    )

    result = final(await run("점검해줘", chat, request_type="duplicate_check"))

    # 다시 부른 호출이 실패해도 결론 칸이 정상인 첫 결과를 버리지 않는다
    assert result["status"] == "completed" and result["draft_check"]["comment_post_id"] == real


def test_step_log_summaries_for_tag_stats_and_search_comments():
    stats = {"post_count": 19, "tags": [{"name": "LLM", "posts": 8}, {"name": "정글생활", "posts": 5}]}
    comments = {"total": 42, "posts": [{"post_id": 62, "comments": [{}, {}]}, {"post_id": 75, "comments": [{}]}]}

    assert agent.summarize_output("tag_stats", stats) == "글 19개: LLM 8, 정글생활 5"
    assert agent.summarize_output("search_comments", comments) == "댓글 42개 중 3개: #62, #75"


def test_step_log_summaries_for_generative_tools():
    thread = {"post_id": 32, "title": "rebase vs merge", "positions": [{}, {}], "resolved": False}
    draft = {"title": "문맥 교환 비용", "tags": ["OS", "문맥교환"]}

    assert agent.summarize_output("summarize_thread", thread) == "#32 rebase vs merge (의견 2명, 답 없음)"
    assert agent.summarize_output("create_post_draft", draft) == "제목: 문맥 교환 비용 / 태그: OS, 문맥교환"


def draft_fields(**overrides):
    return mcp_server.PostDraftFields(
        **({"title": "문맥 교환 비용이 헷갈립니다", "outline": ["공부한 내용", "헷갈리는 점"], "new_tags": []} | overrides)
    )


async def test_writing_help_answer_is_built_from_tool_results_without_final_llm(client, monkeypatch):
    similar = add_post("문맥 교환 비용", indexed=True)  # 가짜 embedding이라 유사도 1.0
    monkeypatch.setattr(mcp_server, "get_chat_model", lambda **_: _StructuredFake(draft_fields()))
    draft = {"body": "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 헷갈립니다"}
    chat = ScriptedChat([calls(("detect_duplicate", draft), ("create_post_draft", draft))], final_text="쓰이면 안 되는 답")

    result = final(await run("제목과 구성을 추천해줘", chat, request_type="writing_help"))

    assert chat.final_messages is None  # 최종 답변 LLM을 부르지 않았다
    assert result["answer"].splitlines() == [
        "**추천 제목:** 문맥 교환 비용이 헷갈립니다",
        "",
        "**본문 구성:**",
        "1. 공부한 내용",
        "2. 헷갈리는 점",
        "",
        "**추천 태그:** 게시판의 태그 중 맞는 것을 찾지 못했습니다.",  # 새 태그 후보도 없었다
        "",
        "**비슷한 기존 글:** 올리기 전에 같은 내용이 있는지 확인해 보세요.",
        f"- [#{similar}] 문맥 교환 비용 (유사도 1.00)",
    ]
    assert result["references"] == [{"post_id": similar, "title": "문맥 교환 비용"}]


async def test_writing_help_falls_back_to_llm_when_draft_tool_fails(client, monkeypatch):
    def broken(**_):
        raise RuntimeError("연결 끊김")

    monkeypatch.setattr(mcp_server, "get_chat_model", broken)
    chat = ScriptedChat([calls(("create_post_draft", {"body": "초안"}))], final_text="초안 도구가 실패해 일반 조언만 드립니다.")

    result = final(await run("구성을 추천해줘", chat, request_type="writing_help"))

    assert result["answer"] == "초안 도구가 실패해 일반 조언만 드립니다."
    assert result["failures"][0]["tool"] == "create_post_draft" and "[llm_unavailable]" in result["failures"][0]["error"]


def test_writing_help_answer_without_outline_or_similar_posts():
    calls_ = [
        {"name": "create_post_draft", "status": "ok", "output": {"title": "제목", "outline": [], "tags": ["OS"]}},
        {"name": "detect_duplicate", "status": "ok", "output": {"similar_posts": [{"post_id": 1, "title": "먼 글", "similarity": 0.6}]}},
    ]
    answer = agent.writing_help_answer(calls_)
    assert "**본문 구성:** 소제목을 만들지 못했습니다." in answer
    assert answer.endswith("**비슷한 기존 글:** 없습니다.")  # 0.73 아래는 비슷한 글로 들지 않는다
    assert agent.writing_help_answer([{"name": "create_post_draft", "status": "error", "output": None}]) is None


class _StructuredFake:
    """생성 tool이 부르는 채팅 모델 자리. 구조화 출력으로 정해 둔 값을 돌려준다."""

    def __init__(self, value):
        self.value = value

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        return self.value


def test_writing_help_answer_marks_new_tags():
    output = {"title": "제목", "outline": ["문제"], "tags": [], "new_tags": ["쿠버네티스", "HPA"]}
    answer = agent.writing_help_answer([{"name": "create_post_draft", "status": "ok", "output": output}])
    assert "**추천 태그:** 게시판에 맞는 태그가 없어 새 태그를 제안합니다. 쿠버네티스(새 태그), HPA(새 태그)" in answer


@pytest.mark.parametrize(
    ("recommended", "tags", "new_tags"),
    [
        (["#os", "쿠버네티스"], ["OS"], []),  # 게시판 태그가 하나라도 있으면 그것만
        (["쿠버네티스", "HPA"], ["쿠버네티스", "HPA"], ["쿠버네티스", "HPA"]),  # 하나도 없을 때만 새 태그
        ([], [], []),
    ],
)
def test_draft_check_keeps_new_tags_only_when_no_board_tag_fits(recommended, tags, new_tags):
    check = draft_check("유사도 0.5로 다른 질문이라 새 글이 낫다", "비슷한 글이 없어 새 글이 낫다", None)
    check.recommended_tags = recommended
    data = agent.clean_draft_check(check, {}, ["OS", "Docker"])
    assert (data["recommended_tags"], data["new_tags"]) == (tags, new_tags)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("학생15님은 rebase가 낫다고 했고 학생 09는 반대했습니다.", "student15님은 rebase가 낫다고 했고 student09는 반대했습니다."),
        ("학생9와 학생150", "student09와 학생150"),  # 결과에 없는 사람(150)은 그대로
        ("student15는 그대로", "student15는 그대로"),
    ],
)
def test_translated_names_are_restored(text, expected):
    assert agent.restore_names(text, {"student15", "student09", "tester"}) == expected


def test_bracketed_korean_post_mention_is_linked():
    assert agent.link_post_mentions("[글 #32] 게시글은 토론입니다. [게시글 7]도", {32: "rebase"}) == "[#32] 게시글은 토론입니다. 도"


def test_draft_check_restores_names_in_related_post_reasons():
    check = draft_check("[#5]과 유사도 0.9로 같은 질문이다", "[#5]의 댓글에 이미 답이 있다", 5)
    check.related_posts[0].reason = "학생04가 답했다"
    check.answer = "학생04의 댓글을 보세요"
    data = agent.clean_draft_check(check, {5: "글"}, [], {"student04"})
    assert data["related_posts"][0]["reason"] == "student04가 답했다" and data["answer"] == "student04의 댓글을 보세요"


def test_seen_authors_collects_post_and_comment_authors():
    calls_ = [{"status": "ok", "output": {"author": "student07", "comments": [{"author": "student15"}]}}, {"status": "error", "output": None}]
    assert agent.seen_authors(calls_) == {"student07", "student15"}
