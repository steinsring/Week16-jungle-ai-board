"""Public thread retrieval for the assistant and duplicate detection."""

from flask import current_app

from src.db import get_db, read_guard
from src.errors import AppError
from src.providers import get_embeddings
from src.providers.embeddings import terms

from .index import index_post, rebuild_index, synchronize

__all__ = ["index_post", "rebuild_index", "search", "detect_duplicate"]


def _validate(field, value):
    if not isinstance(value, str) or not value.strip():
        raise AppError("INVALID_ARGUMENT", "검색할 내용을 입력해 주세요.", field=field)


def search(question, exclude_post_id=None):
    """Rank five eligible chunks, keeping the best score for up to three threads."""
    _validate("question", question)
    if exclude_post_id is not None and (
        type(exclude_post_id) is not int or not 1 <= exclude_post_id < 2**63
    ):
        raise AppError(
            "INVALID_ARGUMENT",
            "제외할 글 번호를 확인해 주세요.",
            field="exclude_post_id",
        )
    with read_guard():
        candidate = (
            get_db()
            .execute(
                "SELECT 1 FROM posts WHERE id IS NOT ? LIMIT 1", (exclude_post_id,)
            )
            .fetchone()
        )
    if candidate is None:
        return []
    index, rows, _ = synchronize()
    excluded = sum(row["post_id"] == exclude_post_id for row in rows.values())
    k = min(index.ntotal, 5 + excluded)
    if not k:
        return []
    embeddings = get_embeddings()
    scores, ids = index.search(embeddings.query(question), k)
    threshold = current_app.config.get(
        "RAG_MIN_SCORE", 0.09 if embeddings.lexical else 0.60
    )
    words = terms(question) if embeddings.lexical else set()
    groups = {}
    eligible = 0
    for score, key in zip(scores[0], ids[0]):
        if score < threshold or eligible == 5:
            break
        row = rows.get(int(key))
        if not row or row["post_id"] == exclude_post_id:
            continue
        eligible += 1
        # Reject accidental feature-hash collisions in lexical search.
        if embeddings.lexical and not words.intersection(
            terms(row["title"] + " " + row["content"])
        ):
            continue
        groups.setdefault(row["post_id"], []).append((float(score), row))

    results = []
    for pid, hits in list(groups.items())[:3]:
        best, first = hits[0]
        hits.sort(key=lambda pair: pair[1]["chunk_index"])
        results.append(
            {
                "post_id": pid,
                "title": first["title"],
                "score": best,
                "content": "\n".join(row["content"] for _, row in hits),
            }
        )
    return results


def detect_duplicate(title, body, exclude_post_id=None):
    _validate("title", title)
    _validate("body", body)
    draft = f"{title}\n{body}"
    words = terms(draft)
    matches = []
    for match in search(draft, exclude_post_id):
        content = match.pop("content")
        common = words.intersection(terms(match["title"] + " " + content))
        if common:
            topics = ", ".join(sorted(common, key=lambda s: (-len(s), s))[:3])
            reason = f"초안과 이 글에서 ‘{topics}’ 표현이 겹칩니다."
        else:
            reason = f"초안과 의미가 가까운 대목입니다. “{content[:100]}”"
        matches.append(dict(match, reason=reason))
    return {"matches": matches}
