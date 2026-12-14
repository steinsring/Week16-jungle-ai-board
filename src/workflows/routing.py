"""Ordered intent rules select the default work for a request."""

import re
from dataclasses import dataclass

from src.posts.queries import check_post_id


@dataclass(frozen=True)
class Call:
    name: str
    args: dict
    id: str | None = None


@dataclass(frozen=True)
class Route:
    intent: str
    defaults: tuple[Call, ...]
    first: bool = False


def post_number(message, post_id):
    if post_id is None:
        match = re.search(r"#(\d{1,19})|(\d{1,19})\s*번", message)
        if match:
            post_id = int(match.group(1) or match.group(2))
            check_post_id(post_id)
    return post_id


def search_call(message):
    return Call("rag_search", {"question": message})


def fallback(message):
    return Route("board_qa", (search_call(message),))


def draft(message):
    return {"title": message.splitlines()[0][:80], "body": message}
