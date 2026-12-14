"""Stateless board tool dispatch shared by MCP and the assistant."""

import json
from time import perf_counter

from src.db import agent_runs
from src.errors import AppError
from src.tool_plugins import get_registry, registry

# Built-in discovery snapshot kept for existing Python clients.
TOOLS = registry.public_schemas()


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
    plugin = get_registry().get(name, agent=agent)
    _validate_input(plugin.inputs, args)
    try:
        result = plugin.execute(**args)
        plugin.outputs.validate(result)
        return result, json.dumps(result, ensure_ascii=False, allow_nan=False)
    except AppError:
        raise
    except TimeoutError as exc:
        raise AppError("TOOL_TIMEOUT", "도구 실행 시간이 초과되었습니다.", 504) from exc
    except Exception as exc:
        raise AppError(
            plugin.error_code, "도구에서 유효한 결과를 받지 못했습니다.", 502
        ) from exc


def call_tool(name, arguments, *, run_id=None, step=None):
    """Reserve the call ID before running the tool, without holding a writer lock."""
    started = perf_counter()
    if not isinstance(name, str):
        raise AppError("INVALID_ARGUMENT", "도구 이름을 확인해 주세요.", field="name")
    if (run_id, step) != (None, None) and not all(
        type(n) is int and 1 <= n <= 2**63 - 1 for n in (run_id, step)
    ):
        raise AppError("INVALID_ARGUMENT", "실행 ID와 호출 순번을 확인해 주세요.")
    call_id = agent_runs.start_tool(name, arguments, run_id, step)
    result_json = error_message = None
    try:
        result, result_json = _invoke(name, arguments, run_id is not None)
        return result
    except AppError as error:
        error_message = f"{error.code}: {error.message}"
        raise
    finally:
        elapsed = int((perf_counter() - started) * 1000)
        agent_runs.finish_tool(call_id, result_json, error_message, elapsed)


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
