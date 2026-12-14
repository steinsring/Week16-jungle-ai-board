"""Coalesce concurrent requests for the same thread revision within each app."""

from concurrent.futures import Future
from threading import Lock

from flask import current_app

from src.errors import AppError
from src.posts import get_post
from src.providers import get_llm

from ._generation import generate, strings


class _SummaryCache:
    def __init__(self):
        self.lock = Lock()
        self.results = {}
        self.pending = {}

    def summarize(self, post):
        comments = post["comments"]
        key = (post["id"], len(comments), comments[-1]["id"] if comments else 0)
        with self.lock:
            if key in self.results:
                return self.results[key], True
            future = self.pending.get(key)
            if future is None:
                self.pending[key] = Future()
        if future is not None:
            return future.result(), True

        # Other threads, including newer revisions, can run while the model works.
        try:
            result = _summarize(post)
        except BaseException as exc:
            with self.lock:
                future = self.pending.pop(key)
            future.set_exception(exc)
            raise
        with self.lock:
            if len(self.results) >= 128:
                self.results.pop(next(iter(self.results)))
            self.results[key] = result
            future = self.pending.pop(key)
        future.set_result(result)
        return result, False


def init_app(app):
    app.extensions["summary_cache"] = _SummaryCache()


def summarize_thread(post_id):
    cache = current_app.extensions["summary_cache"]
    result, cached = cache.summarize(get_post(post_id))
    return dict(result, key_points=list(result["key_points"]), cached=cached)


def _summarize(post):
    comments = post["comments"]
    replies = [c["body"][:500] for c in comments[-100:]]
    if get_llm().offline:
        summary = post["body"][:200]
        points = replies[-5:]
    else:
        result = generate(
            '본문과 댓글의 논점과 이견을 요약하세요. {"summary":"요약","key_points":["논점"]}',
            {"title": post["title"], "body": post["body"], "comments": replies},
        )
        summary = result.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            raise AppError("LLM_ERROR", "요약을 만들 수 없습니다.", 502)
        points = strings(result.get("key_points"))
    return dict(
        post_id=post["id"],
        summary=summary,
        key_points=points,
        comment_count=len(comments),
    )
