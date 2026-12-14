"""State and ordered result collection for one bounded assistant request."""

import json
from dataclasses import dataclass
from time import perf_counter

from src.agent_tools import ToolRunner
from src.db import agent_runs
from src.errors import AppError
from src.tool_plugins import get_registry
from src.workflows.routing import Call, post_number


@dataclass(frozen=True)
class Observation:
    call: Call
    data: dict
    text: str


class AgentSession:
    def __init__(self, message, post_id, system, limit):
        self.start = perf_counter()
        self.message = message
        self.post_id = post_number(message, post_id)
        self.registry = get_registry()
        self.route = self.registry.resolve(message, self.post_id)
        self.run_id = agent_runs.start(message, self.post_id, self.route.intent)
        self.runner = ToolRunner(self.run_id, limit)
        self.request = {
            "message": message,
            "post_id": self.post_id,
            "intent": self.route.intent,
        }
        self.messages = [
            {"role": "system", "content": system + "\n" + self.registry.guidance()},
            self._user_message(),
        ]
        self.observations = []
        self.sources = {}
        self.answer = ""
        self.done = False
        self.synthesize = False

    def _user_message(self):
        return {"role": "user", "content": json.dumps(self.request, ensure_ascii=False)}

    def previous(self, call):
        for item in self.observations:
            if item.call.name == call.name and item.call.args == call.args:
                return item
        return None

    def finish(self, *, synthesize=False):
        self.done = True
        self.synthesize = synthesize

    def _execute(self, calls, *, keep_answer=False):
        results = []
        local = []
        for call, data in self.runner.execute(calls):
            plugin = self.registry.get(call.name, agent=True)
            for ref in plugin.extract_sources(data):
                self.sources[ref["post_id"]] = ref
            text = plugin.format_offline(data, self.message)
            self.observations.append(Observation(call, data, text))
            results.append(data)
            if not keep_answer:
                local.append(text)
                # Preserve successful siblings if the runner reports a failure.
                self.answer = "\n\n".join(local)
        return results

    def execute_one(self, call, *, keep_answer=False):
        """Run a concrete, trusted workflow step without re-entering its handler."""
        return self._execute([call], keep_answer=keep_answer)[0]

    def dispatch(self, calls, *, model):
        """Run independent calls first, then satisfy workflows using their results."""
        independent = []
        workflows = []
        for index, call in enumerate(calls):
            handler = self.registry.workflow(call.name)
            if handler is None:
                independent.append((index, call))
            else:
                workflows.append((index, handler))

        results = [None] * len(calls)
        batch = self._execute([call for _, call in independent])
        for (index, _), data in zip(independent, batch, strict=True):
            results[index] = data
        handled = set()
        for index, handler in workflows:
            if calls[index].name in handled:
                raise AppError(
                    "DUPLICATE_CALL", "동일한 도구 요청이 반복되어 중지했습니다."
                )
            handled.add(calls[index].name)
            results[index] = handler(self)

        if model:
            for call, data in zip(calls, results, strict=True):
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps(data, ensure_ascii=False),
                    }
                )
        else:
            # Server-selected defaults have no provider-issued call IDs.
            self.request["context"] = {
                c.name: data for c, data in zip(calls, results, strict=True)
            }
            self.messages[1] = self._user_message()

        if len(calls) == 1 and not workflows:
            plugin = self.registry.get(calls[0].name, agent=True)
            if plugin.stop_if(results[0]):
                self.finish()

    def result(self, error=None):
        status, reason = "success", "answered"
        if error is not None:
            reason = error.code
            status = (
                "limit_reached"
                if reason in ("DUPLICATE_CALL", "CALL_LIMIT")
                else "failed"
            )
            self.answer = (self.answer + "\n" + error.message).strip()
        elapsed = int((perf_counter() - self.start) * 1000)
        steps = agent_runs.finish(self.run_id, self.answer, status, reason, elapsed)
        return dict(
            run_id=self.run_id,
            intent=self.route.intent,
            answer=self.answer,
            status=status,
            duration_ms=elapsed,
            tools_used=steps,
            references=list(self.sources.values()),
        )
