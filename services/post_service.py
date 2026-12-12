"""All post queries, writes, and normalization, reusable without Flask."""
import re
import logging
from datetime import datetime

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from db.mongo import get_posts_collection

logger = logging.getLogger(__name__)


def _sync_rag_index(post):
    try:
        from services import rag_service

        rag_service.index_post(post)
    except Exception as error:
        # Persisting the post is authoritative. Do not leak exception contents
        # (which can include model URLs or credentials) into logs or responses.
        logger.warning("RAG indexing failed for %s (%s); DB write preserved.", post["id"], type(error).__name__)


class PostNotFoundError(LookupError):
    pass


def _text(value, name, required=False):
    if not isinstance(value, str):
        raise ValueError(f"{name}은(는) 문자열이어야 합니다.")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{name}을(를) 입력해 주세요.")
    return value


def normalize_tags(tags):
    if isinstance(tags, str):
        tags = tags.split(",")
    if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
        raise ValueError("태그는 문자열 목록 또는 쉼표로 구분한 문자열이어야 합니다.")
    return list(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _public(document):
    return {key: value for key, value in document.items() if key != "_id"}


def list_posts(q="", tag="", *, created_from=None, created_before=None, limit=None):
    collection = get_posts_collection()
    query = {}
    q, tag = q.strip(), tag.strip()
    if q:
        pattern = {"$regex": re.escape(q), "$options": "i"}
        query["$or"] = [{"title": pattern}, {"body": pattern}]
    if tag:
        query["tags"] = tag
    dates = {}
    if created_from is not None:
        dates["$gte"] = created_from
    if created_before is not None:
        dates["$lt"] = created_before
    if dates:
        query["created_at"] = dates
    cursor = collection.find(query).sort([("created_at", -1), ("id", -1)])
    if limit is not None:
        cursor = cursor.limit(limit)
    posts = [_public(doc) for doc in cursor]
    total = len(posts) if limit is None else collection.count_documents(query)
    return {"posts": posts, "tags": sorted(collection.distinct("tags")), "total": total}


def get_existing_tags():
    return sorted(get_posts_collection().distinct("tags"))


def refresh_seed_dates(posts):
    """Change only timestamps of existing fixed seed IDs; never insert or replace."""
    collection = get_posts_collection()
    seed_ids = {f"post_{number:03d}" for number in range(1, 33)}
    updated = 0
    for post in posts:
        if post["id"] in seed_ids:
            result = collection.update_one(
                {"id": post["id"]}, {"$set": {"created_at": post["created_at"]}},
            )
            updated += result.modified_count
    return updated


def get_post(post_id):
    document = get_posts_collection().find_one({"id": post_id})
    if document is None:
        raise PostNotFoundError("게시글을 찾을 수 없습니다.")
    return _public(document)


def create_post(title, body, author="", tags=None):
    post = {
        "title": _text(title, "제목", True),
        "body": _text(body, "본문", True),
        "author": _text(author, "작성자") or "익명",
        "tags": normalize_tags([] if tags is None else tags),
        "comments": [],
        "created_at": _now(),
    }
    collection = get_posts_collection()
    # Numeric comparison also works after post_999 and ignores unrelated IDs.
    number = max((int(doc["id"][5:]) for doc in collection.find(
        {"id": {"$regex": r"^post_\d+$"}}, {"id": 1, "_id": 0}
    )), default=0) + 1
    while True:
        candidate = {**post, "id": f"post_{number:03d}"}
        try:
            collection.insert_one(candidate)
        except DuplicateKeyError:
            number += 1
            continue
        public_post = _public(candidate)
        _sync_rag_index(public_post)
        return public_post


def add_comment(post_id, body, author=""):
    comment = {
        "author": _text(author, "작성자") or "익명",
        "body": _text(body, "댓글 내용", True),
        "created_at": _now(),
    }
    document = get_posts_collection().find_one_and_update(
        {"id": post_id}, {"$push": {"comments": comment}},
        return_document=ReturnDocument.AFTER,
    )
    if document is None:
        raise PostNotFoundError("게시글을 찾을 수 없습니다.")
    public_post = _public(document)
    _sync_rag_index(public_post)
    return {"comment": comment, "post": public_post}


def seed_posts(posts):
    """Insert missing seed IDs only, preserving existing posts and comments."""
    collection = get_posts_collection()
    inserted = 0
    for source in posts:
        document = {
            "id": source["id"],
            "title": _text(source["title"], "제목", True),
            "body": _text(source["body"], "본문", True),
            "author": _text(source["author"], "작성자") or "익명",
            "tags": normalize_tags(source["tags"]),
            "created_at": source["created_at"],
            "comments": [{
                "author": _text(c["author"], "작성자") or "익명",
                "body": _text(c["body"], "댓글 내용", True),
                "created_at": c["created_at"],
            } for c in source["comments"]],
        }
        try:
            result = collection.update_one({"id": document["id"]}, {"$setOnInsert": document}, upsert=True)
            inserted += result.upserted_id is not None
        except DuplicateKeyError:
            # Another seed process may have inserted this ID concurrently.
            continue
    return {"inserted": inserted, "total": collection.count_documents({})}
