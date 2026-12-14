"""Tool definitions shared by the MCP transport and the assistant."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from jsonschema import Draft202012Validator, FormatChecker

from src.errors import AppError
from src.workflows.routing import Route, fallback

if TYPE_CHECKING:
    from src.agent_session import AgentSession


def object_schema(properties, required=None):
    """Tool objects reject undeclared fields and require all fields by default."""
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties) if required is None else required,
        "additionalProperties": False,
    }


@dataclass(frozen=True, kw_only=True)
class ToolPlugin:
    schema: dict
    execute: Callable[..., dict]
    format_offline: Callable[[dict, str], str]
    error_code: str
    extract_sources: Callable[[dict], list[dict]] = lambda result: []
    public: bool = True
    guidance: str = ""
    stop_if: Callable[[dict], bool] = lambda result: False
    route: Callable[[str, int | None], Route | None] | None = None
    priority: int = 0
    workflow: Callable[["AgentSession"], dict] | None = None
    inputs: Draft202012Validator = field(init=False, repr=False)
    outputs: Draft202012Validator = field(init=False, repr=False)

    def __post_init__(self):
        for attr, key in (("inputs", "inputSchema"), ("outputs", "outputSchema")):
            schema = self.schema[key]
            Draft202012Validator.check_schema(schema)
            validator = Draft202012Validator(schema, format_checker=FormatChecker())
            object.__setattr__(self, attr, validator)

    @property
    def name(self):
        return self.schema["name"]

    def function(self):
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.schema["description"],
                "parameters": self.schema["inputSchema"],
            },
        }


class ToolRegistry:
    def __init__(self):
        self._plugins = {}

    def register(self, plugin: ToolPlugin):
        if plugin.name in self._plugins:
            raise ValueError(f"Duplicate tool: {plugin.name}")
        self._plugins[plugin.name] = plugin

    def get(self, name, *, agent=False):
        plugin = self._plugins.get(name)
        if plugin is None or (not agent and not plugin.public):
            raise AppError(
                "INVALID_ARGUMENT", "등록되지 않은 도구입니다.", field="name"
            )
        return plugin

    def resolve(self, message, post_id):
        for plugin in sorted(self._plugins.values(), key=lambda p: -p.priority):
            if plugin.route:
                route = plugin.route(message, post_id)
                if route is not None:
                    return route
        return fallback(message)

    def is_public(self, name):
        return name in self._plugins and self._plugins[name].public

    def workflow(self, name):
        # Unknown tools still go through the normal validation and logging path.
        plugin = self._plugins.get(name)
        return plugin.workflow if plugin else None

    def public_schemas(self):
        return [p.schema for p in self._plugins.values() if p.public]

    def functions(self):
        return [p.function() for p in self._plugins.values()]

    def guidance(self):
        return "\n".join(p.guidance for p in self._plugins.values() if p.guidance)
