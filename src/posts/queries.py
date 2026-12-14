"""Read public threads for the board and the MCP tools."""

import json
from datetime import UTC, date, datetime

from src.db import get_db, read_guard
from src.errors import AppError


_POST_FIELDS = """
    p.id, p.title, p.author, p.created_at, p.is_sample,
    EXISTS (SELECT 1 FROM ai_analyses WHERE post_id = p.id) AS has_analysis,
    (SELECT json_group_array(name) FROM (
        SELECT t.name FROM post_tags pt JOIN tags t ON t.id = pt.tag_id
        WHERE pt.post_id = p.id ORDER BY pt.rowid
    )) AS tags
"""


def _utc(value):
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _post(row):
    post = dict(row)
    post["tags"] = json.loads(post["tags"])
    post["created_at"] = _utc(post["created_at"])
    post["is_sample"] = bool(post["is_sample"])
    post["has_analysis"] = bool(post["has_analysis"])
    return post


def check_post_id(post_id):
    if type(post_id) is not int or not 1 <= post_id <= 2**63 - 1:
        raise AppError(
            "INVALID_ARGUMENT", "올바른 글 번호를 입력해 주세요.", field="post_id"
        )


@read_guard()
def get_post(post_id):
    check_post_id(post_id)
    db = get_db()
    row = db.execute(
        f"SELECT {_POST_FIELDS}, p.body, p.fen, p.played_move_uci FROM posts p WHERE p.id = ?",
        (post_id,),
    ).fetchone()
    if row is None:
        raise AppError("POST_NOT_FOUND", "게시글을 찾을 수 없습니다.", 404, "post_id")
    post = _post(row)
    comments = db.execute(
        """SELECT id, author, body, created_at FROM comments
           WHERE post_id = ? ORDER BY created_at, id""",
        (post_id,),
    )
    post["comments"] = [dict(c, created_at=_utc(c["created_at"])) for c in comments]
    return post


def _check_date(field, value):
    if value is None:
        return
    try:
        if date.fromisoformat(value).isoformat() == value:
            return
    except (TypeError, ValueError):
        pass
    raise AppError(
        "INVALID_ARGUMENT", "날짜를 YYYY-MM-DD 형식으로 입력해 주세요.", field=field
    )


def search_posts(keyword=None, tag=None, date_from=None, date_to=None, limit=5):
    """Return exactly the fields declared in the search_posts tool schema."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise AppError(
            "INVALID_ARGUMENT", "조회 수는 1~20 사이의 정수여야 합니다.", field="limit"
        )
    for name, value in (("keyword", keyword), ("tag", tag)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise AppError("INVALID_ARGUMENT", "검색 조건을 확인해 주세요.", field=name)
    _check_date("date_from", date_from)
    _check_date("date_to", date_to)
    if date_from and date_to and date_from > date_to:
        raise AppError(
            "INVALID_ARGUMENT", "종료일은 시작일보다 빠를 수 없습니다.", field="date_to"
        )
    return _query(keyword, tag, limit, date_from=date_from, date_to=date_to)


def list_posts(keyword, tag, page, size, unanswered):
    return _query(keyword, tag, size, page=page, unanswered=unanswered)


@read_guard()
def _query(
    keyword, tag, size, *, page=None, unanswered=False, date_from=None, date_to=None
):
    board = page is not None
    conditions = []
    params = {"size": size, "offset": (page - 1) * size if board else 0}
    if keyword:
        params["keyword"] = keyword.strip()
        match = "instr(lower(p.title), lower(:keyword)) OR instr(lower(p.body), lower(:keyword))"
        if board:
            match += """ OR EXISTS (SELECT 1 FROM comments c
                        WHERE c.post_id = p.id AND instr(lower(c.body), lower(:keyword)))"""
        conditions.append(f"({match})")
    if tag:
        params["tag"] = tag.strip()
        conditions.append("""EXISTS (SELECT 1 FROM post_tags pt JOIN tags t ON t.id = pt.tag_id
                           WHERE pt.post_id = p.id AND t.name = :tag)""")
    if date_from:
        params["start"] = date_from
        conditions.append("date(p.created_at) >= :start")
    if date_to:
        params["end"] = date_to
        conditions.append("date(p.created_at) <= :end")
    if unanswered:
        conditions.append("NOT EXISTS (SELECT 1 FROM comments WHERE post_id = p.id)")
    where = "WHERE " + " AND ".join(conditions) if conditions else ""

    db = get_db()
    rows = db.execute(
        f"""SELECT {_POST_FIELDS}, p.fen IS NOT NULL AS has_position,
            (SELECT count(*) FROM comments WHERE post_id = p.id) AS comment_count
            FROM posts p {where} ORDER BY p.created_at DESC, p.id DESC
            LIMIT :size OFFSET :offset""",
        params,
    )
    items = []
    for row in rows:
        item = _post(row)
        item["has_position"] = bool(item["has_position"])
        if not board:
            del item["has_analysis"], item["is_sample"]
        items.append(item)
    if not board:
        return {"items": items}
    total = db.execute(f"SELECT count(*) FROM posts p {where}", params).fetchone()[0]
    return {
        "items": items,
        "pagination": {
            "page": page,
            "size": size,
            "total_items": total,
            "total_pages": (total + size - 1) // size,
        },
    }
