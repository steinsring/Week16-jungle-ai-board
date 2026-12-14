import re

from src import rag
from src.features import coaching
from src.workflows.routing import Call, Route, draft

from .base import ToolPlugin, object_schema

SCHEMA = {
    "name": "detect_duplicate",
    "description": "질문 초안과 유사한 기존 글을 게시글 RAG로 찾아 유사한 이유를 설명한다.",
    "inputSchema": object_schema(
        {
            "title": {"type": "string", "pattern": "\\S"},
            "body": {"type": "string", "pattern": "\\S"},
            "exclude_post_id": {"type": "integer", "minimum": 1},
        },
        required=["title", "body"],
    ),
    "outputSchema": object_schema(
        {
            "matches": {
                "type": "array",
                "items": object_schema(
                    {
                        "post_id": {"type": "integer", "minimum": 1},
                        "title": {"type": "string", "pattern": "\\S"},
                        "score": {"type": "number"},
                        "reason": {"type": "string", "pattern": "\\S"},
                    }
                ),
                "maxItems": 3,
            }
        }
    ),
}


def route(message, post_id):
    if re.search("중복|비슷한|유사한", message):
        return Route("duplicate_check", (Call("detect_duplicate", draft(message)),))
    return None


def execute(**args):
    return rag.detect_duplicate(**args)


def format_offline(result, message):
    return (
        "\n".join(m["reason"] for m in result["matches"])
        or "유사한 질문을 찾지 못했습니다."
    )


def extract_sources(result):
    return coaching.references(result["matches"])


plugin = ToolPlugin(
    schema=SCHEMA,
    route=route,
    priority=30,
    execute=execute,
    format_offline=format_offline,
    extract_sources=extract_sources,
    error_code="SEARCH_UNAVAILABLE",
    guidance="중복 확인은 detect_duplicate를 사용합니다.",
)
