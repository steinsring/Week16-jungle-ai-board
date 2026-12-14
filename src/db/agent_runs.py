"""Persist assistant executions and read their ordered tool log."""

import json
import sqlite3

from src.db import write_transaction
from src.errors import AppError


def start(message, post_id, intent):
    with write_transaction() as db:
        return db.execute(
            """INSERT INTO agent_runs(post_id,user_query,intent)
               VALUES ((SELECT id FROM posts WHERE id=?),?,?)""",
            (post_id, message, intent),
        ).lastrowid


def finish(run_id, answer, status, reason, elapsed):
    with write_transaction() as db:
        db.execute(
            """UPDATE agent_runs SET final_answer=?, status=?,stop_reason=?,duration_ms=? WHERE id=?""",
            (answer, status, reason, elapsed, run_id),
        )
        steps = db.execute(
            """SELECT step,tool_name AS name,status,duration_ms FROM agent_tool_calls
               WHERE run_id=? ORDER BY step""",
            (run_id,),
        )
        return [dict(step) for step in steps]


def start_tool(name, arguments, run_id, step):
    try:
        payload = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
        with write_transaction() as db:
            return db.execute(
                """INSERT INTO agent_tool_calls
                   (run_id, step, tool_name, arguments_json, status)
                   VALUES (?, ?, ?, ?, 'running')""",
                (run_id, step, name, payload),
            ).lastrowid
    except (TypeError, ValueError, sqlite3.IntegrityError) as exc:
        raise AppError(
            "INVALID_ARGUMENT", "도구 호출 정보가 올바르지 않습니다."
        ) from exc


def finish_tool(call_id, result_json, error_message, elapsed):
    with write_transaction() as db:
        db.execute(
            """UPDATE agent_tool_calls SET result_json = ?, error_message = ?,
               status = ?, duration_ms = ? WHERE id = ?""",
            (
                result_json,
                error_message,
                "success" if result_json is not None else "failed",
                elapsed,
                call_id,
            ),
        )
