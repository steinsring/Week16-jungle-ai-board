from src.workflows.position import analyze_post
from src.workflows.routing import Call, Route, search_call

from .base import ToolPlugin, object_schema

LINE = object_schema(
    {
        "score": object_schema(
            {
                "unit": {"type": "string", "enum": ["cp", "mate"]},
                "value": {"type": "integer"},
            }
        ),
        "pv_uci": {
            "type": "array",
            "items": {"type": "string", "pattern": "^[a-h][1-8][a-h][1-8][qrbn]?$"},
            "minItems": 1,
        },
    }
)

SCHEMA = {
    "name": "analyze_position",
    "description": "한 포지션의 추천 수순을 평가하고 실제 수가 제공되면 그 수로 시작하는 수순도 같은 관점으로 평가한다.",
    "inputSchema": object_schema(
        {
            "fen": {
                "type": "string",
                "pattern": r"\S",
                "description": "수를 두기 전의 전체 FEN. 서버에서 python-chess로 검증한다.",
            },
            "played_move_uci": {
                "type": ["string", "null"],
                "pattern": "^[a-h][1-8][a-h][1-8][qrbn]?$",
            },
        },
        required=["fen"],
    ),
    "outputSchema": object_schema(
        {
            "perspective": {"type": "string", "enum": ["white", "black"]},
            "depth": {"type": "integer", "minimum": 1},
            "best_line": LINE,
            "played_line": {**LINE, "type": ["object", "null"]},
        }
    ),
}


def route(message, post_id):
    if post_id:
        return Route("position_analysis", (Call("analyze_position", {}),), first=True)
    if "포지션 분석" in message:
        return Route("position_analysis", (search_call(message),))
    return None


def execute(**args):
    from src import chess_analysis

    return chess_analysis.analyze_position(**args)


plugin = ToolPlugin(
    schema=SCHEMA,
    route=route,
    priority=10,
    execute=execute,
    format_offline=lambda result, message: "Stockfish 추천 수순 · "
    + " → ".join(result["best_line"]["pv_uci"][:6]),
    error_code="ENGINE_UNAVAILABLE",
    workflow=analyze_post,
    guidance="댓글 요약과 포지션 분석을 함께 요청받으면 구분하여 답하세요.",
)
