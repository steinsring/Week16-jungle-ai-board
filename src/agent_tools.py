"""Schedule independent tool calls within a single assistant turn."""

import asyncio
import json

from flask import current_app

from src.errors import AppError
from src.tools import call_tool
from src.workflows.routing import Call


def _invoke(call: Call, run_id, step):
    try:
        return call_tool(call.name, call.args, run_id=run_id, step=step)
    except AppError as error:
        return error


async def _parallel(calls, run_id, first_step):
    app = current_app._get_current_object()

    def worker(call, step):
        # Never use the parent request's Flask g or SQLite connection.
        with app.app_context():
            return _invoke(call, run_id, step)

    return await asyncio.gather(
        *(
            asyncio.to_thread(worker, call, step)
            for step, call in enumerate(calls, first_step)
        )
    )


class ToolRunner:
    def __init__(self, run_id, limit):
        self.run_id = run_id
        self.limit = limit
        self.used = set()

    def execute(self, calls):
        """Reserve steps before dispatch. Yield successful siblings before stopping."""
        first_step = len(self.used) + 1
        accepted = []
        blocked = None
        for call in calls:
            key = (call.name, json.dumps(call.args, sort_keys=True, ensure_ascii=False))
            if key in self.used:
                blocked = AppError(
                    "DUPLICATE_CALL", "동일한 도구 요청이 반복되어 중지했습니다."
                )
                break
            if len(self.used) >= self.limit:
                blocked = AppError("CALL_LIMIT", "도구 호출 한도에 도달했습니다.")
                break
            self.used.add(key)
            accepted.append(call)

        if len(accepted) > 1:
            results = asyncio.run(_parallel(accepted, self.run_id, first_step))
        elif accepted:
            results = [_invoke(accepted[0], self.run_id, first_step)]
        else:
            results = []

        failure = None
        for call, result in zip(accepted, results, strict=True):
            if isinstance(result, AppError):
                failure = failure or result
            else:
                yield call, result
        if failure or blocked:
            raise failure or blocked
