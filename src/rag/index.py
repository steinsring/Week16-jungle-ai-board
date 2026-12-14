"""Synchronize the FAISS sidecar with public threads committed to SQLite."""

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import NamedTuple

import faiss
import numpy as np
from flask import current_app

from src.db import get_db, read_guard, write_transaction
from src.errors import AppError
from src.posts import get_post
from src.providers import get_embeddings

from .documents import chunks


class _Chunk(NamedTuple):
    post_id: int
    number: int
    content: str
    model: str
    digest: str
    title: str


def _path():
    database = current_app.config["DATABASE"]
    return None if database == ":memory:" else Path(f"{database}.faiss")


def _load(rows, model, dimension):
    if not rows or any(row["embedding_model"] != model for row in rows):
        return None
    path = _path()
    try:
        if path is None:
            index = current_app.extensions.get("rag_memory")
        elif path.exists():
            index = faiss.read_index(str(path))
        else:
            return None
        if (
            isinstance(index, faiss.IndexIDMap2)
            and index.d == dimension
            and index.metric_type == faiss.METRIC_INNER_PRODUCT
            and index.ntotal == len(rows)
            and set(faiss.vector_to_array(index.id_map)) == {row["id"] for row in rows}
        ):
            return index
    except RuntimeError:
        current_app.logger.warning("Unreadable FAISS index. Rebuilding from SQLite.")
    return None


def _save(index):
    path = _path()
    if path is None:
        current_app.extensions["rag_memory"] = index
        return
    # A crash between SQLite commit and rename leaves a mismatched ID set.
    # The next read will detect it and rebuild the sidecar.
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
    try:
        faiss.write_index(index, str(temp))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _sync(post_id, rebuild):
    db = get_db()
    embeddings = get_embeddings()
    model, dimension = embeddings.model_name, embeddings.dimension
    rows = db.execute(
        "SELECT id, post_id, chunk_index, content_hash, embedding_model FROM rag_chunks"
    ).fetchall()
    index = None if rebuild else _load(rows, model, dimension)
    if index is None:
        index = faiss.IndexIDMap2(faiss.IndexFlatIP(dimension))
        if rows:
            post_id = None  # The whole previous index is incompatible.
        previous = {}
    else:
        previous = {(r["post_id"], r["chunk_index"]): r for r in rows}

    if post_id is None:
        with read_guard():
            post_ids = [r[0] for r in db.execute("SELECT id FROM posts")]
    else:
        post_ids = [post_id]
    pending = []
    for pid in post_ids:
        post = get_post(pid)
        for number, content in enumerate(chunks(post)):
            digest = hashlib.sha256(f"{post['title']}\0{content}".encode()).hexdigest()
            row = previous.get((pid, number))
            if row and row["content_hash"] == digest:
                previous.pop((pid, number))
            else:
                pending.append(
                    _Chunk(pid, number, content, model, digest, post["title"])
                )

    stale = [
        row["id"]
        for row in previous.values()
        if post_id is None or row["post_id"] == post_id
    ]
    if not pending and not stale:
        return index, 0

    # Finish every external call before starting a SQLite write transaction.
    vectors = (
        embeddings.documents([(row.title, row.content) for row in pending])
        if pending
        else None
    )
    new_ids = []
    with write_transaction():
        if not index.ntotal:
            db.execute("DELETE FROM rag_chunks")
        elif stale:
            db.executemany("DELETE FROM rag_chunks WHERE id=?", [(i,) for i in stale])
            index.remove_ids(np.array(stale, dtype=np.int64))
        for row in pending:
            cursor = db.execute(
                """INSERT INTO rag_chunks(post_id,chunk_index,content,embedding_model,content_hash)
                   VALUES (?,?,?,?,?)""",
                row[:-1],
            )
            new_ids.append(cursor.lastrowid)
        if new_ids:
            index.add_with_ids(vectors, np.array(new_ids, dtype=np.int64))
    _save(index)
    return index, len(new_ids)


def synchronize(post_id=None, *, rebuild=False):
    """Serialize writers per app, returning a consistent search snapshot."""
    with current_app.extensions.setdefault("rag_lock", Lock()):
        try:
            index, count = _sync(post_id, rebuild)
            if post_id is not None or rebuild:
                return index, {}, count
            with read_guard():
                rows = (
                    get_db()
                    .execute(
                        """SELECT c.id, c.post_id, c.chunk_index, c.content, p.title
                       FROM rag_chunks c JOIN posts p ON p.id = c.post_id"""
                    )
                    .fetchall()
                )
            # File-backed searches already own their index instance.
            if _path() is None:
                index = faiss.clone_index(index)
            return index, {row["id"]: row for row in rows}, count
        except (RuntimeError, OSError) as error:
            raise AppError(
                "SEARCH_UNAVAILABLE", "검색 인덱스를 사용할 수 없습니다.", 503
            ) from error


def index_post(post_id):
    """Refresh a committed thread and return the number of new vectors."""
    return synchronize(post_id)[2]


def rebuild_index():
    """Re-embed the board and return the number of new vectors."""
    return synchronize(rebuild=True)[2]
