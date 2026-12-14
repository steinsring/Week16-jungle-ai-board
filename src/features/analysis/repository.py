"""Persist successful analyses and return the first result saved for a post."""

import json

from src.db import get_db, read_guard, write_transaction


def _decode(row, cached):
    return dict(
        analysis_id=row["id"],
        post_id=row["post_id"],
        analysis_type=row["analysis_type"],
        feedback=json.loads(row["llm_result"]),
        references=json.loads(row["references_json"]),
        engine=json.loads(row["engine_result"]) if row["engine_result"] else None,
        cached=cached,
        created_at=row["created_at"].replace(" ", "T") + "Z",
    )


def _lookup(db, post_id):
    return db.execute(
        "SELECT * FROM ai_analyses WHERE post_id=?", (post_id,)
    ).fetchone()


def find(post_id):
    with read_guard():
        row = _lookup(get_db(), post_id)
    return _decode(row, cached=True) if row else None


def save(post_id, *, analysis_type, engine, feedback, references, model_name):
    values = (
        post_id,
        analysis_type,
        json.dumps(engine) if engine else None,
        json.dumps(feedback),
        json.dumps(references),
        model_name,
    )
    with write_transaction() as db:
        write = db.execute(
            """INSERT INTO ai_analyses
               (post_id,analysis_type,engine_result,llm_result,references_json,model_name)
               VALUES (?,?,?,?,?,?) ON CONFLICT(post_id) DO NOTHING""",
            values,
        )
        # Another process may have inserted the first result during generation.
        row = _lookup(db, post_id)
    return _decode(row, cached=write.rowcount == 0)
