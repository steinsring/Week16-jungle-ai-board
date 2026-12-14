import re

from src.db import get_db, read_guard
from src.features import coaching
from src.workflows.routing import Call, Route, search_call

from .base import ToolPlugin, object_schema

SCHEMA = {
    "name": "summarize_thread",
    "description": "공개 글과 최신 댓글의 핵심 의견과 이견을 요약한다.",
    "inputSchema": object_schema({"post_id": {"type": "integer", "minimum": 1}}),
    "outputSchema": object_schema(
        {
            "post_id": {"type": "integer", "minimum": 1},
            "summary": {"type": "string", "pattern": "\\S"},
            "key_points": {
                "type": "array",
                "items": {"type": "string", "pattern": "\\S"},
            },
            "comment_count": {"type": "integer", "minimum": 0},
            "cached": {"type": "boolean"},
        }
    ),
}


def route(message, post_id):
    if not (re.search("요약|정리|의견", message) and (post_id or "댓글" in message)):
        return None
    combined = re.search(
        r"(?:포지션|국면)(?:을|도|까지)?\s*분석(?:해|하고|\s*부탁|[.!?]?\s*$)",
        message,
    )
    if not post_id:
        if combined:
            return Route("thread_summary", (Call("analyze_position", {}),), first=True)
        return Route("thread_summary", (search_call(message),))
    calls = (Call("summarize_thread", {"post_id": post_id}),)
    if combined:
        calls += (Call("analyze_position", {}),)
    return Route("thread_summary", calls, first=True)


def execute(**args):
    return coaching.summarize_thread(**args)


@read_guard()
def extract_sources(result):
    row = (
        get_db()
        .execute("SELECT id,title FROM posts WHERE id=?", (result["post_id"],))
        .fetchone()
    )
    return [{"post_id": row["id"], "title": row["title"]}] if row else []


plugin = ToolPlugin(
    schema=SCHEMA,
    route=route,
    priority=40,
    execute=execute,
    format_offline=lambda result, message: "\n".join(
        [result["summary"], *result["key_points"]]
    ),
    extract_sources=extract_sources,
    error_code="LLM_ERROR",
    guidance="댓글 요약은 summarize_thread를 사용합니다.",
)
