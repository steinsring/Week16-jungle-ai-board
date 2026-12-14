"""Register built-ins in the public MCP discovery order."""

from flask import current_app, has_app_context

from . import (
    analyze_position,
    detect_duplicate,
    get_post,
    rag_search,
    search_posts,
    suggest_tags,
    summarize_thread,
)
from .base import ToolPlugin, ToolRegistry

__all__ = ["ToolPlugin", "ToolRegistry", "registry", "create_registry", "get_registry"]


def create_registry():
    tools = ToolRegistry()
    for module in (
        search_posts,
        get_post,
        suggest_tags,
        analyze_position,
        summarize_thread,
        detect_duplicate,
        rag_search,
    ):
        tools.register(module.plugin)
    return tools


registry = create_registry()


def get_registry() -> ToolRegistry:
    if has_app_context():
        return current_app.config.get("TOOL_REGISTRY", registry)
    return registry
