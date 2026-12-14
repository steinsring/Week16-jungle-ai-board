"""Validate and commit public contributions before refreshing the search index."""

from flask import current_app

from src.chess_analysis import validate_position
from src.db import write_transaction
from src.errors import AppError

from .queries import _utc, check_post_id


def _text(field, value):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise AppError(
            "INVALID_ARGUMENT", "비어 있지 않은 문자열을 입력해 주세요.", field=field
        )
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise AppError(
            "INVALID_ARGUMENT", "문자 인코딩을 확인해 주세요.", field=field
        ) from exc
    return value.strip()


def _reindex(post_id):
    index_post = current_app.config.get("INDEX_POST")
    if index_post is None:
        return
    try:
        index_post(post_id)
    except Exception:
        # The contribution is committed. A failed HTTP response could cause a duplicate.
        current_app.logger.exception("Could not update the index for post %s", post_id)


def create_post(
    title,
    body,
    author,
    tags=(),
    fen=None,
    played_move_uci=None,
    *,
    is_sample=False,
    reindex=True,
):
    title = _text("title", title)
    body = _text("body", body)
    author = _text("author", author)
    if not isinstance(tags, (list, tuple)):
        raise AppError("INVALID_ARGUMENT", "태그를 목록으로 보내 주세요.", field="tags")
    names = [_text("tags", tag) for tag in tags]
    if fen is None and played_move_uci is not None:
        raise AppError(
            "INVALID_FEN", "실제 수를 두기 전의 FEN을 첨부해 주세요.", field="fen"
        )
    if fen is not None:
        if isinstance(fen, str):
            fen = " ".join(fen.split())
        validate_position(fen, played_move_uci)

    with write_transaction() as db:
        post_id = db.execute(
            """INSERT INTO posts(title, body, author, fen, played_move_uci, is_sample)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (title, body, author, fen, played_move_uci, is_sample),
        ).lastrowid
        for name in names:
            db.execute(
                "INSERT INTO tags(name) VALUES (?) ON CONFLICT(name) DO NOTHING",
                (name,),
            )
            db.execute(
                """INSERT INTO post_tags(post_id, tag_id)
                   SELECT ?, id FROM tags WHERE name = ?
                   ON CONFLICT(post_id, tag_id) DO NOTHING""",
                (post_id, name),
            )
    if reindex:
        _reindex(post_id)
    return post_id


def create_comment(post_id, author, body, *, reindex=True):
    check_post_id(post_id)
    author = _text("author", author)
    body = _text("body", body)
    with write_transaction() as db:
        row = db.execute(
            """INSERT INTO comments(post_id, author, body)
               SELECT id, ?, ? FROM posts WHERE id = ?
               RETURNING id, author, body, created_at""",
            (author, body, post_id),
        ).fetchone()
        if row is None:
            raise AppError(
                "POST_NOT_FOUND", "게시글을 찾을 수 없습니다.", 404, "post_id"
            )
    if reindex:
        _reindex(post_id)
    return dict(row, created_at=_utc(row["created_at"]))
