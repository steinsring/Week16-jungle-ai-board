"""HTTP entry points for the board, coaching and assistant."""

from flask import Blueprint, render_template

from src.chess_analysis import preview_position
from src.coach import analyze_post, rag_answer, references
from src.errors import AppError
from src.http_api import fields, success
from src.posts.queries import check_post_id
from src.tools import call_tool

bp = Blueprint("ai", __name__)


@bp.get("/")
@bp.get("/ask")
@bp.get("/posts/<int:post_id>")
@bp.get("/assistant")
def page(post_id=None):
    return render_template("index.html")


@bp.post("/api/positions/validate")
def preview():
    return success(preview_position(**fields(("fen",), ("played_move_uci",))))


@bp.post("/api/posts/<int:post_id>/analysis")
def analysis(post_id):
    return success(analyze_post(post_id))


@bp.post("/api/posts/<int:post_id>/summary")
def summary(post_id):
    return success(call_tool("summarize_thread", {"post_id": post_id}))


@bp.post("/api/tags/suggest")
def tags():
    return success(call_tool("suggest_tags", fields(("title", "body"))))


def _question(field, value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 3000:
        raise AppError(
            "INVALID_ARGUMENT", "질문을 1~3000자로 입력해 주세요.", field=field
        )
    return value.strip()


@bp.post("/api/rag/ask")
def ask():
    from src.rag import search

    data = fields(("question",), ("exclude_post_id",))
    question = _question("question", data["question"])
    exclude = data.get("exclude_post_id")
    if exclude is not None:
        check_post_id(exclude)
    matches = search(question, exclude_post_id=exclude)
    return success(
        {
            "answer": rag_answer(question, matches),
            "references": references(matches),
            "has_evidence": bool(matches),
        }
    )


@bp.post("/api/agent/run")
def assistant():
    from src.agent import run

    data = fields(("message",), ("post_id",))
    post_id = data.get("post_id")
    if post_id is not None:
        check_post_id(post_id)
    return success(run(_question("message", data["message"]), post_id))
