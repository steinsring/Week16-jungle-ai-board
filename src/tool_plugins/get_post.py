from .base import ToolPlugin, object_schema

SCHEMA = {
    "name": "get_post",
    "description": "게시글 ID로 질문 본문, 첨부 포지션과 댓글을 조회한다.",
    "inputSchema": object_schema({"post_id": {"type": "integer", "minimum": 1}}),
    "outputSchema": object_schema(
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
            "body": {"type": "string", "pattern": "\\S"},
            "fen": {
                "type": ["string", "null"],
                "pattern": "\\S",
                "description": "수를 두기 전의 전체 FEN. 서버에서 python-chess로 검증한다.",
            },
            "played_move_uci": {
                "type": ["string", "null"],
                "pattern": "^[a-h][1-8][a-h][1-8][qrbn]?$",
            },
            "is_sample": {"type": "boolean"},
            "has_analysis": {"type": "boolean"},
            "comments": {
                "type": "array",
                "items": object_schema(
                    {
                        "id": {"type": "integer", "minimum": 1},
                        "author": {"type": "string", "pattern": "\\S"},
                        "body": {"type": "string", "pattern": "\\S"},
                        "created_at": {"type": "string", "format": "date-time"},
                    }
                ),
            },
        }
    ),
}


def execute(**args):
    from src import posts

    return posts.get_post(**args)


plugin = ToolPlugin(
    schema=SCHEMA,
    execute=execute,
    format_offline=lambda result, message: result["body"],
    extract_sources=lambda result: [
        {"post_id": result["id"], "title": result["title"]}
    ],
    error_code="SEARCH_UNAVAILABLE",
    guidance="등록된 포지션은 get_post로 시작합니다.",
)
