"""Stateless board tool dispatch shared by MCP and the assistant."""

import json
import sqlite3
from pathlib import Path
from time import perf_counter

from jsonschema import Draft202012Validator, FormatChecker

from src import chess_analysis, posts
from src.db import get_db
from src.errors import AppError


_FILE = Path(__file__).resolve().parents[1] / "docs/mcp-tools.json"
TOOLS = json.loads(_FILE.read_text(encoding="utf-8"))["tools"]

# The assistant can request evidence, but MCP clients only see the six public tools.
RAG_SEARCH = {
    "name": "rag_search",
    "description": "질문에 답할 근거가 있는 게시글을 검색한다.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "pattern": r"\S"},
            "exclude_post_id": {"type": "integer", "minimum": 1},
        },
        "required": ["question"],
        "additionalProperties": False,
    },
    "outputSchema": {
        "type": "object",
        "properties": {
            "matches": {
                "type": "array",
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "post_id": {"type": "integer", "minimum": 1},
                        "title": {"type": "string", "pattern": r"\S"},
                        "score": {"type": "number"},
                        "content": {"type": "string", "pattern": r"\S"},
                    },
                    "required": ["post_id", "title", "score", "content"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["matches"],
        "additionalProperties": False,
    },
}
_VALIDATORS = {
    spec["name"]: (
        Draft202012Validator(spec["inputSchema"], format_checker=FormatChecker()),
        Draft202012Validator(spec["outputSchema"], format_checker=FormatChecker()),
    )
    for spec in [*TOOLS, RAG_SEARCH]
}


def _dispatch(name, args):
    if name == "search_posts":
        return posts.search_posts(**args)
    if name == "get_post":
        return posts.get_post(**args)
    if name == "analyze_position":
        return chess_analysis.analyze_position(**args)
    if name == "suggest_tags":
        from src.coach import suggest_tags

        return suggest_tags(**args)
    if name == "summarize_thread":
        from src.coach import summarize_thread

        return summarize_thread(**args)
    if name == "detect_duplicate":
        from src.rag import detect_duplicate

        return detect_duplicate(**args)
    if name == "rag_search":
        from src.rag import search

        return {"matches": search(args["question"], args.get("exclude_post_id"))}
    raise AppError("INVALID_ARGUMENT", "등록되지 않은 도구입니다.", field="name")


def _validate_input(validator, args):
    error = next(validator.iter_errors(args), None)
    if error is None:
        return
    field = next(iter(error.path), None)
    if error.validator == "required":
        field = next(key for key in error.validator_value if key not in args)
    elif error.validator == "additionalProperties":
        field = next(key for key in args if key not in validator.schema["properties"])
    raise AppError(
        "INVALID_ARGUMENT", "도구 입력 항목과 형식을 확인해 주세요.", field=field
    )


def _invoke(name, args, agent):
    if name not in _VALIDATORS or (name == "rag_search" and not agent):
        raise AppError("INVALID_ARGUMENT", "등록되지 않은 도구입니다.", field="name")
    inputs, outputs = _VALIDATORS[name]
    _validate_input(inputs, args)
    try:
        result = _dispatch(name, args)
        outputs.validate(result)
        return result, json.dumps(result, ensure_ascii=False, allow_nan=False)
    except AppError:
        raise
    except TimeoutError as exc:
        raise AppError("TOOL_TIMEOUT", "도구 실행 시간이 초과되었습니다.", 504) from exc
    except Exception as exc:
        code = {
            "analyze_position": "ENGINE_UNAVAILABLE",
            "suggest_tags": "LLM_ERROR",
            "summarize_thread": "LLM_ERROR",
        }.get(name, "SEARCH_UNAVAILABLE")
        raise AppError(code, "도구에서 유효한 결과를 받지 못했습니다.", 502) from exc


def call_tool(name, arguments, *, run_id=None, step=None):
    """Reserve the call ID before running the tool, without holding a writer lock."""
    started = perf_counter()
    if not isinstance(name, str):
        raise AppError("INVALID_ARGUMENT", "도구 이름을 확인해 주세요.", field="name")
    if (run_id, step) != (None, None) and not all(
        type(n) is int and 1 <= n <= 2**63 - 1 for n in (run_id, step)
    ):
        raise AppError("INVALID_ARGUMENT", "실행 ID와 호출 순번을 확인해 주세요.")
    db = get_db()
    try:
        payload = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
        with db:
            call_id = db.execute(
                """INSERT INTO agent_tool_calls
                   (run_id, step, tool_name, arguments_json, status)
                   VALUES (?, ?, ?, ?, 'running')""",
                (run_id, step, name, payload),
            ).lastrowid
    except (TypeError, ValueError, sqlite3.IntegrityError) as exc:
        raise AppError(
            "INVALID_ARGUMENT", "도구 호출 정보가 올바르지 않습니다."
        ) from exc

    result_json = error_message = None
    try:
        result, result_json = _invoke(name, arguments, run_id is not None)
        return result
    except AppError as error:
        error_message = f"{error.code}: {error.message}"
        raise
    finally:
        with db:
            db.execute(
                """UPDATE agent_tool_calls SET result_json = ?, error_message = ?,
                   status = ?, duration_ms = ? WHERE id = ?""",
                (
                    result_json,
                    error_message,
                    "success" if result_json is not None else "failed",
                    int((perf_counter() - started) * 1000),
                    call_id,
                ),
            )


def handle_tool_call(name, arguments):
    try:
        result = call_tool(name, arguments)
    except AppError as error:
        text = json.dumps(error.as_dict(), ensure_ascii=False)
        return {"content": [{"type": "text", "text": text}], "isError": True}
    return {
        "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
        "structuredContent": result,
        "isError": False,
    }
