"""Coordinate retrieval, optional chess analysis, and feedback for one post."""

from threading import Lock
from weakref import WeakValueDictionary

from src.features import coaching
from src.posts.queries import check_post_id, get_post
from src.providers import get_llm

from . import repository


class AnalysisService:
    def __init__(self, search, analyze_position):
        self.search = search
        self.analyze_position = analyze_position
        self._guard = Lock()
        self._locks = WeakValueDictionary()

    def analyze_post(self, post_id):
        check_post_id(post_id)
        # Only active requests keep a strong reference to their post's lock.
        with self._guard:
            lock = self._locks.setdefault(post_id, Lock())
        with lock:
            cached = repository.find(post_id)
            if cached is not None:
                return cached
            return self._generate(get_post(post_id))

    def _generate(self, post):
        post_id = post["id"]
        matches = self.search(
            post["title"] + "\n" + post["body"], exclude_post_id=post_id
        )
        engine = None
        if post["fen"]:
            engine = self.analyze_position(
                fen=post["fen"], played_move_uci=post["played_move_uci"]
            )
        if not matches and not engine:
            return dict(
                post_id=post_id,
                analysis_type="insufficient",
                engine=None,
                feedback={"summary": coaching.NO_EVIDENCE},
                references=[],
                cached=False,
            )

        feedback = coaching.feedback(post, engine, matches)
        if not engine:
            mode = "rag"
        elif matches:
            mode = "hybrid"
        else:
            mode = "stockfish"
            feedback["summary"] = (
                "관련 글이 부족해 엔진 분석만 제공합니다. " + feedback["summary"]
            )
        return repository.save(
            post_id,
            analysis_type=mode,
            engine=engine,
            feedback=feedback,
            references=coaching.references(matches),
            model_name=get_llm().model_name,
        )
