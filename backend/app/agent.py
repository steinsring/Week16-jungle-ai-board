"""게시판 Agent: 요청을 분류하고, MCP tool을 골라 부르며 정보를 모은 뒤 최종 답변을 만든다.

    classify ──▶ decide ──(tool을 골랐다)──▶ act ──▶ decide …
                   └──(충분하다 / 한도)──▶ finalize ──▶ 끝

- classify: 요청 유형을 정한다. 요청에 유형이 지정되어 있으면 LLM을 부르지 않는다.
- decide:   LLM이 이 유형에 허락된 tool 중에서 부를 것을 고른다. 첫 라운드는 tool 호출을 강제한다.
- act:      고른 tool을 MCP 클라이언트로 부른다. 같은 인자 재호출, tool별 횟수 초과는 실행하지 않고 막는다.
- finalize: 모은 결과로 최종 답변을 만든다. 사용한 tool, 실패, 한도 알림은 코드가 실행 기록에서 붙인다.

각 단계는 이벤트로 나가고(LangGraph custom stream), run_agent가 받아 agent_runs.steps에 쌓으면서 호출자에게 넘긴다.
호출자가 중간에 그만 받으면(브라우저 연결이 끊김) 실행을 멈추고 cancelled로 기록한다.
"""

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any, Literal, TypedDict
from zoneinfo import ZoneInfo

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from mcp import Client
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from app import mcp_server
from app.config import settings
from app.db import SessionLocal
from app.llm import get_chat_model
from app.models import AgentRun, Tag

logger = logging.getLogger(__name__)

MAX_ROUNDS = 5  # LLM이 tool을 고르는 최대 횟수
MAX_TOOL_CALLS = 10  # 한 실행에서 실제로 부르는 tool의 총수
MAX_CALLS_PER_TOOL = 3  # 한 실행에서 같은 tool을 부르는 최대 횟수
LLM_ATTEMPTS = 2  # Raon이 같은 말을 반복하다 한도에 걸리면 한 번 다시 부른다
TOOL_RESULT_CHARS = 6000  # LLM에게 돌려주는 tool 결과 길이 상한
DRAFT_TOOLS = ("detect_duplicate", "suggest_tags", "create_post_draft")  # title, body는 LLM이 아니라 코드가 초안으로 채운다
DRAFT_ARGS = ("title", "body")
MIN_REASON_CHARS = 15  # 점검 결과의 설명 칸이 이보다 짧으면 다시 부른다
KST = ZoneInfo("Asia/Seoul")

RequestType = Literal[
    "board_question", "duplicate_check", "writing_help", "comment_summary", "moderation", "weekly_report", "other"
]
TYPE_LABELS: dict[str, str] = {
    "board_question": "게시판 질문 답변",
    "duplicate_check": "중복 글 확인",
    "writing_help": "글쓰기 보조",
    "comment_summary": "댓글 요약",
    "moderation": "운영자 보조",
    "weekly_report": "주간 리포트",
    "other": "기타",
}
# 유형마다 쓸 수 있는 tool. 앞에 둔 것이 그 유형의 주 tool이다
TYPE_TOOLS: dict[str, list[str]] = {
    "board_question": ["rag_search", "search_posts", "get_post"],
    "duplicate_check": ["detect_duplicate", "get_post", "suggest_tags", "search_posts"],
    "writing_help": ["create_post_draft", "detect_duplicate", "search_posts", "get_post"],
    "comment_summary": ["summarize_thread", "get_post", "search_posts"],
    "moderation": ["search_posts", "search_comments", "get_post"],
    "weekly_report": ["tag_stats", "search_posts", "get_post"],
}
TYPE_GUIDES: dict[str, str] = {
    "board_question": "rag_search로 질문과 관련된 글을 찾는다. 글 전체나 댓글이 필요하면 get_post로 읽는다. "
    "rag_search 결과의 below_threshold가 true면 게시판에 근거가 없을 가능성이 크다.",
    "duplicate_check": "① detect_duplicate로 초안과 비슷한 글을 찾는다. ② 유사도가 높은 글 1~2개를 get_post로 읽어 "
    "정말 같은 질문인지, 댓글에 이미 답이 있는지 확인한다. ③ suggest_tags로 태그 후보를 받는다.",
    "writing_help": "create_post_draft로 추천 제목, 본문 구성(소제목), 태그를 받는다. "
    "필요하면 detect_duplicate로 비슷한 글을 찾아 제목과 구성을 참고한다.",
    "comment_summary": "요청에 글 ID가 있으면 summarize_thread로 요약을 받는다. ID가 없으면 search_posts로 글을 찾은 뒤 summarize_thread를 부른다. "
    "요약에 없는 세부(코드, 정확한 문장)가 필요할 때만 get_post로 원문을 읽는다.",
    "moderation": "search_posts를 order_by=\"comments\"로 불러 댓글이 많은 글을 찾는다. 그중 5~6개의 ID를 post_ids로, limit=40으로 "
    "search_comments에 넘겨 댓글을 한꺼번에 읽고, 의견이 맞서거나 말투가 거친 곳이 있는지 본다. "
    "그런 곳이 보이는 글은 get_post로 본문까지 읽어 확인한다. 한 글만 읽고 판단하지 않는다.",
    "weekly_report": "tag_stats에 since와 until을 주어 기간 안 글의 태그별 글 수와 앞 기간과의 차이를 먼저 본다. "
    "많이 나온 태그 2~3개는 search_posts에 tag와 같은 since, until을 주어 어떤 글인지 확인하고 대표 글을 고른다. "
    "'이번 주', '요즘', '최근'은 아래의 최근 7일로 본다. '지난주', '12월 첫째 주'처럼 다른 기간을 말하면 그 기간을 쓴다.",
}
FINAL_GUIDES: dict[str, str] = {
    "board_question": "질문에 답한다. 근거로 쓴 글은 문장 끝에 [#글번호]처럼 표시한다. tool 결과에 답이 없으면 게시판에서 근거를 "
    "찾지 못했다고 말한다.",
    "duplicate_check": "초안이 기존 글과 중복인지 판단하고 새 글로 올릴지, 기존 글에 댓글을 달지 제안한다. "
    "같은 질문이 이미 있고 댓글에 답이 있으면 그 글에 댓글로 이어 묻기를 권한다(comment_post_id). "
    "초안이 기존 글과 다른 점을 묻는다면 새 글을 권한다(comment_post_id는 null).",
    "writing_help": "추천 제목(1~3개), 추천 태그, 본문 구성 제안을 준다. create_post_draft 결과가 있으면 그 제목, 구성, 태그를 바탕으로 쓴다. "
    "본문을 대신 써 주지 않고, 초안에 없는 내용을 더하지 않는다.",
    "comment_summary": "글의 질문과 댓글 흐름(누가 어떤 의견을 냈고 어떻게 정리됐는지)을 요약한다. 글 번호를 [#글번호]처럼 표시한다. "
    "summarize_thread 결과가 있으면 그 요약과 사람별 의견을 바탕으로 쓰고 새 내용을 더하지 않는다.",
    "moderation": "의견이 맞서거나 말투가 거친 댓글이 있는 글을 [#글번호]처럼 글 번호와 함께 알려 주고, 어떤 점이 문제인지 짧게 설명한다. "
    "없으면 없다고 말한다.",
    "weekly_report": "기간 안에 많이 나온 주제를 3~5개로 묶어, 주제마다 대표 글을 [#글번호]처럼 보여 준다. "
    "답의 첫 줄에 실제로 본 기간(YYYY-MM-DD ~ YYYY-MM-DD)과 그 기간의 글 수를 밝힌다. "
    "글 수는 직접 세지 말고 tag_stats의 숫자를 쓴다.",
}

LIMIT_NOTE_ROUNDS = f"반복 한도 {MAX_ROUNDS}회에 닿아 여기까지 모은 정보로 답했습니다."
LIMIT_NOTE_TOOL_CALLS = f"tool 호출 한도 {MAX_TOOL_CALLS}개에 닿아 여기까지 모은 정보로 답했습니다."


# ---------- LLM 출력 형식 ----------


class Classification(BaseModel):
    request_type: RequestType = Field(description="요청 유형")
    reason: str = Field(description="그렇게 분류한 이유 한 문장")


class RelatedPost(BaseModel):
    post_id: int
    title: str
    reason: str = Field(description="초안과 어떻게 관련되는지 한 문장")


class DraftCheck(BaseModel):
    # 근거를 먼저 쓰고 결정을 나중에 쓰게 칸 순서를 둔다.
    # "새 글 / 댓글" 결정은 따로 받지 않고 comment_post_id 하나로 받는다. 두 칸으로 받으면 Raon이
    # 이유에는 "댓글"을 쓰고 결정 칸에는 new_post를 넣는 일이 여러 번 있었다. 결정은 코드가 이 값으로 정한다.
    duplicate_reason: str = Field(
        description="중복 판단의 근거 1~2문장. 가장 비슷한 글을 [#글번호]로 들고, 그 유사도와 초안과 같은 점·다른 점을 쓴다"
    )
    duplicate_level: Literal["high", "possible", "low"] = Field(
        description="high: 같은 질문이 이미 있다. possible: 겹치는 부분이 있다. low: 겹치지 않는다"
    )
    related_posts: list[RelatedPost] = Field(description="참고할 기존 글. tool 결과에 나온 글만")
    suggestion_reason: str = Field(
        description="새 글로 올릴지, 기존 글에 댓글을 달지 판단한 이유 1~2문장. 근거가 된 글을 [#글번호]로 들고, "
        "그 글의 댓글에 이미 답이 있는지 쓴다"
    )
    comment_post_id: int | None = Field(
        description="새 글 대신 댓글을 달 기존 글 ID. 같은 질문이 이미 있으면 그 글 ID, 새 글로 올리는 게 낫다면 null"
    )
    improved_title: str = Field(description="질문이 잘 드러나게 고친 제목")
    recommended_tags: list[str] = Field(
        description="추천 태그 3~5개. suggest_tags 결과(게시판 태그)를 쓴다. suggest_tags 결과가 비었을 때만 초안의 핵심 주제로 새 태그 1~3개를 만든다"
    )
    answer: str = Field(
        description="사용자에게 보여 줄 요약 2~4문장. comment_post_id와 같은 결론이어야 한다. 글은 [#글번호]처럼 쓴다"
    )


# ---------- 상태와 프롬프트 ----------


class AgentState(TypedDict, total=False):
    request: str
    requested_type: str | None  # 화면이 지정한 유형
    draft: dict[str, str] | None  # 화면이 넘긴 초안 원문(title, body)
    request_type: str  # 처리할 유형
    messages: list[BaseMessage]
    rounds: int
    calls: list[dict[str, Any]]  # 실행했거나 막은 tool 호출 기록
    notes: list[str]  # 코드가 최종 답변에 붙이는 알림
    done: bool  # decide가 더 부르지 않기로 했거나 한도에 닿았다
    result: dict[str, Any]


def today() -> str:
    now = datetime.now(KST)
    return f"{now:%Y-%m-%d} ({'월화수목금토일'[now.weekday()]})"


CLASSIFY_PROMPT = """너는 정글 학습 게시판의 AI 도우미다. 사용자 요청을 아래 유형 중 하나로 분류한다.

- board_question: 게시판 글을 근거로 개념이나 문제를 묻거나, 어떤 내용을 다룬 글을 찾아 달라는 요청
- duplicate_check: 쓰려는 질문이나 초안을 새 글로 올려도 되는지, 비슷한 글이 이미 있는지 묻는 요청
- writing_help: 쓰려는 글의 제목, 태그, 구성을 추천해 달라는 요청
- comment_summary: 특정 글의 댓글이나 토론 흐름을 정리해 달라는 요청
- moderation: 논쟁이 심하거나 문제가 될 만한 글·댓글이 있는지 봐 달라는 운영자 요청
- weekly_report: 특정 기간(이번 주 등)에 많이 나온 주제나 동향을 알려 달라는 요청
- other: 위 어디에도 맞지 않는 요청"""


def recent_week() -> tuple[str, str]:
    """오늘을 포함한 최근 7일(한국 시간). 주간 리포트의 '이번 주'다. 날짜 계산은 LLM에게 맡기지 않는다."""
    until = datetime.now(KST).date()
    return (until - timedelta(days=6)).isoformat(), until.isoformat()


def agent_system_prompt(request_type: str) -> str:
    guide = TYPE_GUIDES[request_type]
    if request_type == "weekly_report":
        since, until = recent_week()
        guide += f"\n최근 7일: since={since}, until={until}"
    return f"""너는 정글 학습 게시판의 AI 도우미다. 오늘은 {today()}이다.
요청 유형: {TYPE_LABELS[request_type]}

tool을 불러 답에 필요한 정보를 모은다. {guide}
- 필요한 정보를 다 모았으면 tool을 더 부르지 말고 "충분합니다"라고만 답한다. 최종 답변은 다음 단계에서 따로 쓴다.
- 같은 tool을 같은 인자로 다시 부르지 않는다. 앞 결과를 쓴다.
- tool이 실패하면 오류 메시지를 읽고 인자를 고쳐 한 번 더 시도하거나, 다른 tool로 대신한다."""


def final_system_prompt(request_type: str) -> str:
    return f"""너는 정글 학습 게시판의 AI 도우미다. 오늘은 {today()}이다.
아래 tool 결과만 근거로 사용자 요청에 답한다. tool 결과에 없는 글이나 내용을 지어내지 않는다.
{FINAL_GUIDES[request_type]}
실패한 tool이 있으면 그 때문에 무엇을 확인하지 못했는지 답에 밝힌다. 한국어로 간결하게, 존댓말로 쓴다. 사람 이름(student15 등)은 tool 결과에 나온 그대로 쓴다.
tool 이름이나 결과의 칸 이름(resolved, positions 등)은 답에 쓰지 않고 뜻을 풀어 쓴다(예: resolved가 true면 \"댓글에서 답이 나왔습니다\")."""


def final_user_message(request: str, calls: list[dict[str, Any]]) -> str:
    blocks = []
    for call in calls:
        head = f"[{call['name']}] {json.dumps(call['args'], ensure_ascii=False)}"
        if call["status"] == "ok":
            blocks.append(f"{head}\n{_clip(json.dumps(call['output'], ensure_ascii=False))}")
        elif call["status"] == "error":
            blocks.append(f"{head}\n실패: {call['error']}")
    results = "\n\n".join(blocks) or "(실행된 tool이 없다)"
    return f"사용자 요청:\n{request}\n\ntool 결과:\n{results}"


def _clip(text: str) -> str:
    return text if len(text) <= TOOL_RESULT_CHARS else text[:TOOL_RESULT_CHARS] + " …(잘림)"


async def _ainvoke_with_retry(call: Callable[[], Awaitable[Any]]) -> Any:
    for attempt in range(LLM_ATTEMPTS):
        try:
            return await call()
        except Exception:
            if attempt == LLM_ATTEMPTS - 1:
                raise
            logger.warning("LLM 호출 실패, 다시 시도합니다", exc_info=True)


class EmptyAnswer(RuntimeError):
    """LLM이 오류 없이 빈 답을 돌려줬다. Raon은 추론에 출력 토큰 상한을 다 쓰면 본문 없이 끝난다."""


class TruncatedAnswer(RuntimeError):
    """출력 토큰 상한에 닿아 답변 끝이 잘렸다. 잘린 본문을 text에 담는다."""

    def __init__(self, text: str, detail: str):
        super().__init__(detail)
        self.text = text


TRUNCATED_NOTE = "답변이 출력 길이 한도에 닿아 끝부분이 잘렸을 수 있습니다."


async def _final_text(chat: BaseChatModel, messages: list[BaseMessage]) -> str:
    """최종 답변 본문. 비었거나(EmptyAnswer) 상한에 닿아 잘렸으면(TruncatedAnswer) 예외로 알려 다시 부르게 한다."""
    reply = await chat.ainvoke(messages)
    text = (reply.content if isinstance(reply.content, str) else str(reply.content)).strip()
    meta = getattr(reply, "response_metadata", {}) or {}
    usage = meta.get("token_usage") or {}
    detail = (
        f"finish_reason={meta.get('finish_reason')}, completion_tokens={usage.get('completion_tokens')}, "
        f"reasoning_tokens={(usage.get('completion_tokens_details') or {}).get('reasoning_tokens')}"
    )
    if not text:
        raise EmptyAnswer(f"빈 답변({detail})")
    if meta.get("finish_reason") == "length":
        raise TruncatedAnswer(text, f"잘린 답변({detail})")
    return text


class ThinDraftCheck(RuntimeError):
    """점검 결과의 설명 칸이 내용 없이 짧다("similar_posts", "새 글 금지"). 결과를 check에 담는다."""

    def __init__(self, check: "DraftCheck", fields: list[str]):
        super().__init__(f"짧은 설명 칸: {', '.join(fields)}")
        self.check = check


NUMBERED = re.compile(r"#\s*\d+|\d+\s*번")  # 인용 꼴이 아니어도 글 번호를 든 표기("#23", "23번")


def thin_reasons(check: "DraftCheck") -> list[str]:
    """너무 짧거나, 관련 글을 들었는데 글 번호가 하나도 없는 설명 칸."""
    cites_posts = bool(check.related_posts) or check.comment_post_id is not None

    def numbered(text: str) -> bool:
        return bool(POST_MENTION.search(text) or NUMBERED.search(text))

    return [
        name
        for name in ("duplicate_reason", "suggestion_reason")
        if len(text := getattr(check, name).strip()) < MIN_REASON_CHARS or (cites_posts and not numbered(text))
    ]


async def _draft_check(chat: BaseChatModel, messages: list[BaseMessage]) -> "DraftCheck":
    check = await chat.with_structured_output(DraftCheck).ainvoke(messages)
    if not check.answer.strip():
        raise EmptyAnswer("빈 요약(answer)")
    if fields := thin_reasons(check):
        raise ThinDraftCheck(check, fields)
    return check


async def _draft_check_with_retry(chat: BaseChatModel, messages: list[BaseMessage]) -> "DraftCheck":
    """점검 결과를 받는다. 실패하거나 설명이 짧으면 다시 부른다.

    끝내 설명이 짧은 결과밖에 없으면 그것을 쓴다. 결론 칸은 정상이라서다. 다시 부른 호출이 오류로 끝나도
    앞에서 받은 짧은 결과가 있으면 버리지 않는다.
    """
    fallback: DraftCheck | None = None
    for attempt in range(LLM_ATTEMPTS):
        try:
            return await _draft_check(chat, messages)
        except ThinDraftCheck as e:
            fallback = e.check
            logger.warning("점검 결과의 %s, 다시 시도합니다", e)
        except Exception:
            if attempt == LLM_ATTEMPTS - 1 and fallback is None:
                raise
            logger.warning("점검 결과 LLM 호출 실패, 다시 시도합니다", exc_info=True)
    return fallback


def _call_key(name: str, args: dict[str, Any]) -> str:
    return name + json.dumps(args, ensure_ascii=False, sort_keys=True)


def openai_tool(tool) -> dict[str, Any]:
    """MCP tools/list의 tool 하나를 LLM에 넘길 function 형식으로 바꾼다.

    초안 tool은 title, body를 schema에서 뺀다. 실행 때 act가 초안을 넣는다. Raon은 긴 초안을 인자로 옮겨 적는 데
    10초 넘게 걸렸다(같은 초안이 요청에 있어도 옮기지 않으면 0.2초).
    """
    parameters, description = tool.input_schema, tool.description or ""
    if tool.name in DRAFT_TOOLS:
        parameters = {
            **parameters,
            "properties": {k: v for k, v in parameters.get("properties", {}).items() if k not in DRAFT_ARGS},
            "required": [r for r in parameters.get("required", []) if r not in DRAFT_ARGS],
        }
        description += "\n초안(제목, 본문)은 시스템이 넣으므로 인자로 옮기지 않는다."
    return {"type": "function", "function": {"name": tool.name, "description": description, "parameters": parameters}}


def draft_from_request(request: str) -> dict[str, str]:
    """화면이 초안 원문을 넘기지 않은 요청에서 초안을 꺼낸다. "제목:" 줄과 "본문:" 뒤를 쓰고, "본문:"이 없으면 요청 전체가 본문이다."""
    title_line = re.search(r"(?m)^\s*제목\s*:\s*(.*)$", request)
    title = title_line.group(1).strip() if title_line else ""
    body_start = re.search(r"본문\s*:\s*", request)
    body = request[body_start.end():].strip() if body_start else ""
    return {
        "title": "" if title in ("(없음)", "없음") else title[:200],
        "body": (body or request.strip())[:20000],
    }


# ---------- 그래프 ----------


def build_graph(
    client: Client,
    tool_specs: dict[str, dict[str, Any]],
    run_id: int,
    chat: BaseChatModel,
    final_chat: BaseChatModel | None = None,
):
    """chat은 분류와 tool 선택에, final_chat은 최종 답변에 쓴다(주지 않으면 chat). 최종 답변은 추론 강도를 낮춘다."""
    final_chat = final_chat or chat

    async def classify(state: AgentState) -> AgentState:
        emit = get_stream_writer()
        if state.get("requested_type"):
            request_type, by, reason = state["requested_type"], "screen", "요청에 유형이 지정되어 분류를 건너뛰었다"
        else:
            try:
                c = await _ainvoke_with_retry(
                    lambda: chat.with_structured_output(Classification).ainvoke(
                        [SystemMessage(CLASSIFY_PROMPT), HumanMessage(state["request"])]
                    )
                )
                request_type, by, reason = c.request_type, "llm", c.reason
            except Exception as e:
                logger.exception("요청 분류 실패")
                request_type, by, reason = "other", "fallback", f"분류 LLM 호출 실패({type(e).__name__})"
        handled = "board_question" if request_type == "other" else request_type
        notes = [] if handled == request_type else ["어느 유형에도 맞지 않아 게시판 질문으로 처리했습니다."]
        emit(
            {
                "type": "classified",
                "request_type": request_type,
                "label": TYPE_LABELS[request_type],
                "handled_as": handled,
                "by": by,
                "reason": reason,
                "tools": TYPE_TOOLS[handled],
            }
        )
        return {
            "request_type": handled,
            "messages": [SystemMessage(agent_system_prompt(handled)), HumanMessage(state["request"])],
            "rounds": 0,
            "calls": [],
            "notes": notes,
            "done": False,
        }

    async def decide(state: AgentState) -> AgentState:
        emit = get_stream_writer()
        calls = state["calls"]
        executed = [c for c in calls if c["status"] != "blocked"]
        stop_note = None
        if state["rounds"] >= MAX_ROUNDS:
            stop_note = LIMIT_NOTE_ROUNDS
        elif len(executed) >= MAX_TOOL_CALLS:
            stop_note = LIMIT_NOTE_TOOL_CALLS
        available = [
            name
            for name in TYPE_TOOLS[state["request_type"]]
            if sum(c["name"] == name for c in executed) < MAX_CALLS_PER_TOOL
        ]
        if stop_note is None and not available:
            stop_note = f"이 유형에서 쓸 수 있는 tool을 모두 {MAX_CALLS_PER_TOOL}번씩 불러 여기까지 모은 정보로 답했습니다."
        if stop_note:
            emit({"type": "limit", "message": stop_note})
            return {"done": True, "notes": state["notes"] + [stop_note]}

        first = state["rounds"] == 0
        llm = chat.bind_tools([tool_specs[n] for n in available], tool_choice="required" if first else None)
        try:
            ai: AIMessage = await _ainvoke_with_retry(lambda: llm.ainvoke(state["messages"]))
        except Exception as e:
            logger.exception("tool 선택 LLM 호출 실패")
            note = f"tool을 고르는 LLM 호출이 실패해({type(e).__name__}) 여기까지 모은 정보로 답했습니다."
            emit({"type": "limit", "message": note})
            return {"done": True, "notes": state["notes"] + [note]}

        round_no = state["rounds"] + 1
        chosen = [{"name": tc["name"], "args": tc["args"]} for tc in ai.tool_calls]
        emit({"type": "decided", "round": round_no, "tool_calls": chosen, "available": available, "forced": first})
        return {"messages": state["messages"] + [ai], "rounds": round_no, "done": not ai.tool_calls}

    async def act(state: AgentState) -> AgentState:
        emit = get_stream_writer()
        calls = list(state["calls"])
        replies: list[ToolMessage] = []
        allowed = TYPE_TOOLS[state["request_type"]]
        for tc in state["messages"][-1].tool_calls:
            name, args = tc["name"], tc["args"]
            if name in DRAFT_TOOLS:  # 판정 입력은 LLM이 옮겨 쓴 것이 아니라 사용자가 쓴 그대로
                args = {**args, "title": state["draft"]["title"], "body": state["draft"]["body"]}
            executed = [c for c in calls if c["status"] != "blocked"]
            blocked = None
            if name not in allowed:
                blocked = f"이 요청 유형에서는 {name}을(를) 쓸 수 없다. 쓸 수 있는 tool: {', '.join(allowed)}"
            elif any(c["key"] == _call_key(name, args) for c in executed):
                blocked = "이미 같은 인자로 호출했다. 앞 결과를 써라."
            elif sum(c["name"] == name for c in executed) >= MAX_CALLS_PER_TOOL:
                blocked = f"{name}은(는) 한 실행에서 {MAX_CALLS_PER_TOOL}번까지만 부를 수 있다."
            elif len(executed) >= MAX_TOOL_CALLS:
                blocked = f"한 실행에서 tool은 모두 {MAX_TOOL_CALLS}번까지만 부를 수 있다."

            record: dict[str, Any] = {"name": name, "args": args, "key": _call_key(name, args)}
            if blocked:
                record |= {"status": "blocked", "error": blocked}
                emit({"type": "blocked", "name": name, "args": args, "reason": blocked})
                replies.append(ToolMessage(content=f"[blocked] {blocked}", tool_call_id=tc["id"]))
                calls.append(record)
                continue

            emit({"type": "tool_started", "name": name, "args": args})
            started = time.perf_counter()
            result = await client.call_tool(name, args, meta={mcp_server.RUN_ID_META_KEY: run_id})
            duration_ms = round((time.perf_counter() - started) * 1000)
            if result.is_error:
                error = "\n".join(c.text for c in result.content if getattr(c, "text", None))
                record |= {"status": "error", "error": error, "duration_ms": duration_ms}
                content = error
            else:
                record |= {"status": "ok", "output": result.structured_content, "duration_ms": duration_ms}
                content = _clip(json.dumps(result.structured_content, ensure_ascii=False))
            emit(
                {
                    "type": "tool_finished",
                    "name": name,
                    "args": args,
                    "ok": not result.is_error,
                    "error": record.get("error"),
                    "duration_ms": duration_ms,
                    "summary": summarize_output(name, record.get("output")),
                }
            )
            replies.append(ToolMessage(content=content, tool_call_id=tc["id"]))
            calls.append(record)
        return {"messages": state["messages"] + replies, "calls": calls}

    async def finalize(state: AgentState) -> AgentState:
        emit = get_stream_writer()
        request_type, calls = state["request_type"], state["calls"]
        messages = [SystemMessage(final_system_prompt(request_type)), HumanMessage(final_user_message(state["request"], calls))]
        notes = list(state["notes"])
        draft_check = None
        try:
            if request_type == "duplicate_check":
                check = await _draft_check_with_retry(final_chat, messages)
                draft_check = clean_draft_check(check, seen_posts(calls), board_tag_names(), seen_authors(calls))
                answer = draft_check["answer"]
            elif request_type == "writing_help" and (built := writing_help_answer(calls)):
                answer = built  # 생성 tool 결과를 LLM이 옮기며 내용을 더하지 않게 코드가 만든다
            else:
                try:
                    text = await _ainvoke_with_retry(lambda: _final_text(final_chat, messages))
                except TruncatedAnswer as e:  # 다시 불러도 잘렸으면 잘린 답이라도 보여 주고 알린다
                    text = e.text
                    notes.append(TRUNCATED_NOTE)
                answer = restore_names(link_post_mentions(text, seen_posts(calls)), seen_authors(calls))
            status = "completed"
        except Exception as e:
            logger.exception("최종 답변 생성 실패")
            answer = f"최종 답변을 만들지 못했습니다({type(e).__name__}). 아래 tool 결과를 직접 확인해 주세요."
            status = "failed"

        result = {
            "request_type": request_type,
            "label": TYPE_LABELS[request_type],
            "status": status,
            "answer": answer.strip(),
            "draft_check": draft_check,
            "references": references(answer, draft_check, calls) if status == "completed" else [],
            "tools_used": tools_used(calls),
            "failures": [{"tool": c["name"], "error": c["error"]} for c in calls if c["status"] == "error"],
            "blocked": [{"tool": c["name"], "reason": c["error"]} for c in calls if c["status"] == "blocked"],
            "notes": notes,
            "rounds": state["rounds"],
        }
        emit({"type": "final", "result": result})
        return {"result": result}

    def after_decide(state: AgentState) -> str:
        return "finalize" if state["done"] else "act"

    graph = StateGraph(AgentState)
    graph.add_node("classify", classify)
    graph.add_node("decide", decide)
    graph.add_node("act", act)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "decide")
    graph.add_conditional_edges("decide", after_decide, ["act", "finalize"])
    graph.add_edge("act", "decide")
    graph.add_edge("finalize", END)
    return graph.compile()


# ---------- 결과 정리 ----------


def tools_used(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """실제로 실행한 tool을 처음 부른 순서대로, 호출 횟수와 실패 횟수와 함께."""
    used: dict[str, dict[str, Any]] = {}
    for c in calls:
        if c["status"] == "blocked":
            continue
        entry = used.setdefault(c["name"], {"tool": c["name"], "calls": 0, "failed": 0})
        entry["calls"] += 1
        entry["failed"] += c["status"] == "error"
    return list(used.values())


SIMILAR_SHOWN = 3  # 글쓰기 보조 답에 보여 줄 비슷한 글 수


def writing_help_answer(calls: list[dict[str, Any]]) -> str | None:
    """글쓰기 보조의 답. create_post_draft가 성공했으면 그 결과와 detect_duplicate 결과로 만들고, 아니면 None(LLM이 답한다)."""
    drafts = [c["output"] for c in calls if c["name"] == "create_post_draft" and c["status"] == "ok"]
    if not drafts:
        return None
    draft = drafts[-1]
    lines = [f"**추천 제목:** {draft['title']}", ""]
    if draft["outline"]:
        lines.append("**본문 구성:**")
        lines += [f"{i}. {heading}" for i, heading in enumerate(draft["outline"], 1)]
    else:
        lines.append("**본문 구성:** 소제목을 만들지 못했습니다.")
    if draft["tags"]:
        tags = ", ".join(draft["tags"])
    elif draft.get("new_tags"):
        tags = "게시판에 맞는 태그가 없어 새 태그를 제안합니다. " + ", ".join(f"{t}(새 태그)" for t in draft["new_tags"])
    else:
        tags = "게시판의 태그 중 맞는 것을 찾지 못했습니다."
    lines += ["", f"**추천 태그:** {tags}"]

    duplicates = [c["output"] for c in calls if c["name"] == "detect_duplicate" and c["status"] == "ok"]
    if duplicates:
        similar = [p for p in duplicates[-1]["similar_posts"] if p["similarity"] >= mcp_server.DUPLICATE_POSSIBLE]
        lines.append("")
        if similar:
            lines.append("**비슷한 기존 글:** 올리기 전에 같은 내용이 있는지 확인해 보세요.")
            lines += [f"- [#{p['post_id']}] {p['title']} (유사도 {p['similarity']:.2f})" for p in similar[:SIMILAR_SHOWN]]
        else:
            lines.append("**비슷한 기존 글:** 없습니다.")
    return "\n".join(lines)


def references(answer: str, draft_check: dict[str, Any] | None, calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """답변 아래에 링크로 보여 줄 참고 게시글.

    답변이 [#ID]로 인용한 글(중복 글 확인은 관련 글도)을 나온 순서대로 담는다. tool 결과에 나온 글만 담는다.
    인용이 하나도 없으면 Agent가 get_post로 직접 읽은 글을 담는다.
    """
    seen = seen_posts(calls)
    ids = [int(i) for i in re.findall(r"\[#(\d+)\]", answer)]
    if draft_check:
        ids += [p["post_id"] for p in draft_check["related_posts"]]
        if draft_check["comment_post_id"] is not None:
            ids.append(draft_check["comment_post_id"])
    if not any(i in seen for i in ids):
        ids = [c["output"]["id"] for c in calls if c["name"] == "get_post" and c["status"] == "ok"]
    return [{"post_id": i, "title": seen[i]} for i in dict.fromkeys(ids) if i in seen]


def seen_posts(calls: list[dict[str, Any]]) -> dict[int, str]:
    """tool 결과에 나온 글 ID와 제목. LLM이 지어낸 글 번호를 거르는 데 쓴다."""
    seen: dict[int, str] = {}

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            pid = value.get("post_id", value.get("id"))
            if isinstance(pid, int) and isinstance(value.get("title"), str):
                seen.setdefault(pid, value["title"])
            for v in value.values():
                visit(v)
        elif isinstance(value, list):
            for v in value:
                visit(v)

    for c in calls:
        if c["status"] == "ok":
            visit(c["output"])
    return seen


POST_MENTION = re.compile(
    r"\[#\s*(?:글|post)?\s*(?:ID|번호)?\]?\s*(\d+)\]?"  # [#글 41], [#글ID] 32, [#post 7], [#글번호 5]
    r"|\[\s*(?:게시글|글|post)\s*#?\s*(\d+)\s*\]"  # [글 #32], [게시글 32]
    r"|\b(?:post_id|post|게시글|글)\s*#?(\d+)(?:번)?(?![\d\]])"  # post 23, 글 5번, 게시글 #23
)


def link_post_mentions(text: str, seen: dict[int, str]) -> str:
    """"post 23", "글 23번" 같은 표기를 화면이 링크로 바꾸는 [#23]으로 고친다.

    tool 결과에 나온 글만 [#ID]가 된다. 결과에 없는 글을 [#ID] 꼴로 인용하면(지어냈거나 지시의 예시를 따라 쓴 경우)
    그 인용을 문장에서 지운다. 링크만 풀면 "#32" 같은 글자가 남아 실제 글처럼 읽힌다.
    "post 999"처럼 인용 꼴이 아닌 표기는 건드리지 않는다.
    """
    gone = "\x00"  # 지운 인용 자리 표시

    def fix(m: re.Match) -> str:
        post_id = int(next(g for g in m.groups() if g))
        if post_id in seen:
            return f"[#{post_id}]"
        return gone if m.group(0).startswith("[") else m.group(0)

    text = POST_MENTION.sub(fix, text)
    if gone in text:  # 지운 인용과 붙어 있던 쉼표, 빈 괄호, 공백을 정리한다. 줄 끝 공백 두 칸(마크다운 줄바꿈)은 둔다
        text = re.sub(rf"[ \t]*,[ \t]*{gone}|{gone}[ \t]*,[ \t]*|{gone}", "", text)
        text = re.sub(r"[ \t]*\(\s*\)", "", text)
        text = re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", text)
        text = re.sub(r"(?m)^[ \t]+(?=\S)|[ \t]+(?=[,.)])", "", text)
    return text


def seen_authors(calls: list[dict[str, Any]]) -> set[str]:
    """tool 결과에 나온 글쓴이와 댓글 단 사람 이름."""
    names: set[str] = set()

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("author"), str):
                names.add(value["author"])
            for v in value.values():
                visit(v)
        elif isinstance(value, list):
            for v in value:
                visit(v)

    for c in calls:
        if c["status"] == "ok":
            visit(c["output"])
    return names


def restore_names(text: str, authors: set[str]) -> str:
    """LLM이 "student15"를 "학생15", "학생 15"로 옮겨 쓰면 tool 결과에 나온 이름으로 되돌린다."""
    for name in authors:
        if m := re.fullmatch(r"student0*(\d+)", name):
            text = re.sub(rf"학생\s?0*{m.group(1)}(?!\d)", name, text)
    return text


def board_tag_names() -> list[str]:
    with SessionLocal() as db:
        return list(db.scalars(select(Tag.name)))


def clean_draft_check(
    check: DraftCheck, seen: dict[int, str], board_tags: list[str], authors: set[str] = frozenset()
) -> dict[str, Any]:
    """tool 결과에 없는 글은 버리고 제목은 실제 제목으로 바꾼다. 댓글 대상 글이 있으면 댓글, 없으면 새 글을 제안한다.

    추천 태그에 게시판 태그가 하나라도 있으면 그것만 남기고, 하나도 없을 때만 새 태그를 남겨 new_tags로 표시한다.
    """
    data = check.model_dump()
    for key in ("answer", "duplicate_reason", "suggestion_reason"):
        data[key] = restore_names(link_post_mentions(data[key], seen), authors)
    data["related_posts"] = [
        {**p, "title": seen[p["post_id"]], "reason": restore_names(p["reason"], authors)}
        for p in data["related_posts"]
        if p["post_id"] in seen
    ]
    if data["comment_post_id"] not in seen:  # 지어낸 글 번호
        data["comment_post_id"] = None
    data["suggestion"] = "comment" if data["comment_post_id"] is not None else "new_post"
    existing, new = mcp_server.split_new_tags(data["recommended_tags"], board_tags)
    data["recommended_tags"], data["new_tags"] = (existing, []) if existing else (new, new)
    return data


def summarize_output(name: str, output: Any) -> str | None:
    """단계 로그에 보여 줄 tool 결과 한 줄."""
    if not isinstance(output, dict):
        return None
    if name == "get_post":
        return f"#{output['id']} {output['title']} (댓글 {len(output['comments'])}개)"
    if name == "search_posts":
        return f"{output['total']}개 중 {len(output['posts'])}개: " + ", ".join(f"#{p['id']}" for p in output["posts"][:8])
    if name in ("detect_duplicate", "rag_search"):
        posts = output.get("similar_posts", output.get("posts", []))
        head = f"중복 가능성 {output['level']}, " if name == "detect_duplicate" else ("근거 약함, " if output["below_threshold"] else "")
        return head + ", ".join(f"#{p['post_id']}({p['similarity']:.2f})" for p in posts[:5])
    if name == "suggest_tags":
        return ", ".join(t["name"] for t in output["tags"]) or "맞는 게시판 태그 없음"
    if name == "summarize_thread":
        state = "답 있음" if output["resolved"] else "답 없음"
        return f"#{output['post_id']} {output['title']} (의견 {len(output['positions'])}명, {state})"
    if name == "create_post_draft":
        tags = output["tags"] or [f"{t}(새)" for t in output.get("new_tags", [])]
        return f"제목: {output['title']} / 태그: {', '.join(tags) or '없음'}"
    if name == "tag_stats":
        return f"글 {output['post_count']}개: " + ", ".join(f"{t['name']} {t['posts']}" for t in output["tags"][:6])
    if name == "search_comments":
        shown = sum(len(p["comments"]) for p in output["posts"])
        return f"댓글 {output['total']}개 중 {shown}개: " + ", ".join(f"#{p['post_id']}" for p in output["posts"][:8])
    return None


# ---------- 실행 ----------


async def run_agent(
    request: str,
    *,
    request_type: str | None = None,
    chat: BaseChatModel | None = None,
    draft: dict[str, str] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Agent를 실행하며 단계 이벤트를 내보낸다. 모든 이벤트는 agent_runs.steps에도 쌓인다."""
    with SessionLocal() as db:
        run = AgentRun(request=request, request_type=request_type, steps=[])
        db.add(run)
        db.commit()
        run_id = run.id

    started = time.perf_counter()
    steps: list[dict[str, Any]] = []
    finished = False  # final이나 error를 기록했다

    def record(event: dict[str, Any]) -> dict[str, Any]:
        nonlocal finished
        event = {**event, "elapsed_ms": round((time.perf_counter() - started) * 1000)}
        steps.append(event)
        values: dict[str, Any] = {"steps": steps}
        if event["type"] == "classified":
            values["request_type"] = event["handled_as"]
        if event["type"] in ("final", "error"):
            finished = True
            result = event.get("result")
            values |= {
                "status": result["status"] if result else "failed",
                "final_answer": result["answer"] if result else None,
                "result": result,
                "finished_at": func.now(),
            }
        if event["type"] == "cancelled":
            values |= {"status": "cancelled", "finished_at": func.now()}
        with SessionLocal() as db:
            db.execute(update(AgentRun).where(AgentRun.id == run_id).values(**values))
            db.commit()
        return event

    # 그래프는 따로 띄운 작업에서 돌리고 이벤트는 큐로 받는다. MCP Client의 TaskGroup 안에서 yield하면
    # 호출자가 중간에 생성기를 닫을 때 GeneratorExit가 TaskGroup 예외로 감싸져 나오기 때문이다.
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def produce() -> None:
        try:
            async with Client(mcp_server.mcp) as client:
                tool_specs = {t.name: openai_tool(t) for t in (await client.list_tools()).tools}
                final_chat = None if chat else get_chat_model(reasoning_effort=settings.agent_final_reasoning_effort)
                graph = build_graph(client, tool_specs, run_id, chat or get_chat_model(), final_chat)
                initial: AgentState = {
                    "request": request,
                    "requested_type": request_type,
                    "draft": draft or draft_from_request(request),
                }
                async for part in graph.astream(initial, stream_mode="custom", version="v2"):
                    queue.put_nowait(record(part["data"]))
        except Exception as e:
            logger.exception("Agent 실행 실패 (run %d)", run_id)
            queue.put_nowait(record({"type": "error", "message": f"Agent 실행 중 오류가 났습니다({type(e).__name__})."}))
        finally:
            queue.put_nowait(None)  # 끝 표시

    queue.put_nowait(record({"type": "started", "run_id": run_id, "request": request}))
    task = asyncio.create_task(produce())
    try:
        while (event := await queue.get()) is not None:
            yield event
        await task
    finally:  # 끝까지 받지 않고 나간 경우: 작업이 취소됐거나(CancelledError) 생성기가 닫혔다(GeneratorExit)
        if not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if not finished:
            record({"type": "cancelled", "message": "연결이 끊겨 실행을 멈췄습니다."})
