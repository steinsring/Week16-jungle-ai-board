import re

from src.features import coaching
from src.workflows.routing import Call, Route, draft

from .base import ToolPlugin, object_schema

SCHEMA = {
    "name": "suggest_tags",
    "description": "작성 중인 질문의 제목과 본문에서 태그를 추천한다. 게시글을 저장하지 않는다.",
    "inputSchema": object_schema(
        {
            "title": {"type": "string", "pattern": "\\S"},
            "body": {"type": "string", "pattern": "\\S"},
        }
    ),
    "outputSchema": object_schema(
        {
            "suggested_tags": {
                "type": "array",
                "items": {"type": "string", "pattern": "\\S"},
                "uniqueItems": True,
            }
        }
    ),
}


def route(message, post_id):
    if re.search("태그|제목|글쓰기|초안", message):
        return Route("writing_assist", (Call("suggest_tags", draft(message)),))
    return None


def execute(**args):
    return coaching.suggest_tags(**args)


def format_offline(result, message):
    return f"제목 제안 · {message.splitlines()[0][:60]}\n추천 태그 · " + ", ".join(
        result["suggested_tags"]
    )


plugin = ToolPlugin(
    schema=SCHEMA,
    route=route,
    priority=20,
    execute=execute,
    format_offline=format_offline,
    error_code="LLM_ERROR",
    guidance="글쓰기는 suggest_tags를 사용하고 태그를 추천할 때는 제목도 제시하세요.",
)
