from src.features import coaching

from .base import ToolPlugin, object_schema

SCHEMA = {
    "name": "search_posts",
    "description": "제목·본문 키워드, 태그, UTC 작성일로 글을 필터링한다. 조건이 없으면 최신 글을 조회한다.",
    "inputSchema": object_schema(
        {
            "keyword": {"type": "string", "pattern": "\\S"},
            "tag": {"type": "string", "pattern": "\\S"},
            "date_from": {"type": "string", "format": "date"},
            "date_to": {"type": "string", "format": "date"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
        },
        required=[],
    ),
    "outputSchema": object_schema(
        {
            "items": {
                "type": "array",
                "items": object_schema(
                    {
                        "id": {"type": "integer", "minimum": 1},
                        "title": {"type": "string", "pattern": "\\S"},
                        "author": {"type": "string", "pattern": "\\S"},
                        "tags": {
                            "type": "array",
                            "items": {"type": "string", "pattern": "\\S"},
                            "uniqueItems": True,
                        },
                        "created_at": {"type": "string", "format": "date-time"},
                        "comment_count": {"type": "integer", "minimum": 0},
                        "has_position": {"type": "boolean"},
                    }
                ),
                "maxItems": 20,
            }
        }
    ),
}


def execute(**args):
    from src import posts

    return posts.search_posts(**args)


def format_offline(result, message):
    return "\n".join(p["title"] for p in result["items"]) or coaching.NO_EVIDENCE


def extract_sources(result):
    return [{"post_id": p["id"], "title": p["title"]} for p in result["items"]]


plugin = ToolPlugin(
    schema=SCHEMA,
    execute=execute,
    format_offline=format_offline,
    extract_sources=extract_sources,
    error_code="SEARCH_UNAVAILABLE",
)
