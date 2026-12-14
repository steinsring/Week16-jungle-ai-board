from src import rag
from src.features import coaching

from .base import ToolPlugin, object_schema

SCHEMA = {
    "name": "rag_search",
    "description": "질문에 답할 근거가 있는 게시글을 검색한다.",
    "inputSchema": object_schema(
        {
            "question": {"type": "string", "pattern": "\\S"},
            "exclude_post_id": {"type": "integer", "minimum": 1},
        },
        required=["question"],
    ),
    "outputSchema": object_schema(
        {
            "matches": {
                "type": "array",
                "maxItems": 3,
                "items": object_schema(
                    {
                        "post_id": {"type": "integer", "minimum": 1},
                        "title": {"type": "string", "pattern": "\\S"},
                        "score": {"type": "number"},
                        "content": {"type": "string", "pattern": "\\S"},
                    }
                ),
            }
        }
    ),
}


def execute(question, exclude_post_id=None):
    return {"matches": rag.search(question, exclude_post_id)}


def format_offline(result, message):
    return (
        "\n".join(m["content"][:400] for m in result["matches"]) or coaching.NO_EVIDENCE
    )


def extract_sources(result):
    return coaching.references(result["matches"])


plugin = ToolPlugin(
    schema=SCHEMA,
    execute=execute,
    format_offline=format_offline,
    extract_sources=extract_sources,
    error_code="SEARCH_UNAVAILABLE",
    public=False,
    stop_if=lambda result: not result["matches"],
    guidance="게시판 질문은 rag_search를 사용합니다.",
)
