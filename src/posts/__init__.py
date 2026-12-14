"""Public board routes and read-only MCP services."""

from flask import Blueprint, request

from src.errors import AppError

from .queries import get_post, list_posts, search_posts
from .writes import create_comment, create_post

__all__ = ["bp", "get_post", "search_posts", "create_post", "create_comment"]

bp = Blueprint("posts", __name__, url_prefix="/api")


def _success(data):
    return {"success": True, "data": data, "error": None}


def _positive_int(field, default, maximum):
    raw = request.args.get(field, str(default))
    if raw.isdecimal() and len(raw) <= len(str(maximum)) and 1 <= int(raw) <= maximum:
        return int(raw)
    raise AppError(
        "INVALID_ARGUMENT",
        f"{field} 값은 1~{maximum} 사이의 정수여야 합니다.",
        field=field,
    )


@bp.get("/post")
def index():
    unanswered = request.args.get("unanswered", "0").lower()
    if unanswered not in ("0", "1", "false", "true"):
        raise AppError(
            "INVALID_ARGUMENT", "미답변 필터 값을 확인해 주세요.", field="unanswered"
        )
    return _success(
        list_posts(
            request.args.get("keyword", "").strip(),
            request.args.get("tag", "").strip(),
            _positive_int("page", 1, 2**31 - 1),
            _positive_int("size", 10, 100),
            unanswered in ("1", "true"),
        )
    )


@bp.get("/post/<int:post_id>")
def detail(post_id):
    return _success(get_post(post_id))


def _fields(required, optional=()):
    data = request.get_json()
    if not isinstance(data, dict):
        raise AppError("INVALID_ARGUMENT", "JSON 객체를 보내 주세요.")
    for field in required:
        if field not in data:
            raise AppError(
                "INVALID_ARGUMENT", "필수 항목을 입력해 주세요.", field=field
            )
    for field in data:
        if field not in required and field not in optional:
            raise AppError("INVALID_ARGUMENT", "지원하지 않는 항목입니다.", field=field)
    return data


@bp.post("/posts")
def publish():
    fields = _fields(("author", "title", "body"), ("tags", "fen", "played_move_uci"))
    return _success({"id": create_post(**fields)}), 201


@bp.post("/posts/<int:post_id>/comments")
def comment(post_id):
    fields = _fields(("author", "body"))
    return _success(create_comment(post_id, **fields)), 201
