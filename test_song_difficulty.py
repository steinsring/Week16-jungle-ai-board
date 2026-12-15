import json
import sqlite3
import unittest
from contextlib import contextmanager

from database import SCHEMA
from score_analysis import ANALYSIS_VERSION, pack
from song_agent import SongAgent
from song_catalog import SongCatalog
from song_score_search import score_title_candidates


class SongDifficultyDatabase:
    def __init__(self):
        self.store = sqlite3.connect(":memory:")
        self.store.row_factory = sqlite3.Row
        self.store.executescript(SCHEMA)
        for song_id, title, artist, count in (
            ("hero", "히어로", "LUCY", 18),
            ("letter", "LETTER", "유다빈밴드", 10),
            ("voyage", "항해", "유다빈밴드", 18),
            ("start", "시작", "가호", 12),
        ):
            self.store.execute("INSERT INTO songs VALUES (?, ?, ?, '', '', '[]', '', '', '')", (song_id, title, artist))
            start = {"part_id": "drums", "bar": 0, "q": 3.125}
            end = {**start, "q": 3.875}
            metrics = [{"name": "드럼", "instrument": "drums", "count": count, "evidence": {"start": start, "end": end}}]
            timeline = pack([{"label": "33", "beat_quarters": 1}])
            self.store.execute("INSERT INTO score_analyses VALUES (?, ?, ?, ?, ?, zeroblob(1))",
                               (song_id, song_id + "-score", ANALYSIS_VERSION, json.dumps(metrics), timeline))

    @contextmanager
    def connection(self):
        yield self.store

    def record_tool_call(self, call):
        pass

    def record_agent_run(self, run):
        pass


class Local:
    mode = "local"


class ModelChoosingDifficulty:
    mode = "raon"

    def generate(self, instructions, data):
        return "PART"

    def select_song_tools(self, messages, tools, *, required):
        if messages[-1]["role"] == "tool":
            result_id = json.loads(messages[-1]["content"])["id"]
            return {"content": json.dumps({"use": [result_id]})}
        offered = {tool["function"]["name"] for tool in tools}
        assert {"search_score_difficulty", "search_score_section", "resolve_songs"} <= offered
        part = "drums" if "드럼" in messages[-1]["content"] else "unspecified"
        arguments = json.dumps({"song": "히어로", "artist": "LUCY", "part": part, "order": "hard"})
        return {"tool_calls": [{"id": "one", "function": {"name": "search_score_difficulty", "arguments": arguments}}]}


class SongDifficultyTests(unittest.TestCase):
    def setUp(self):
        self.database = SongDifficultyDatabase()
        self.addCleanup(self.database.store.close)
        self.catalog = SongCatalog(self.database)

    def test_hero_drums_and_clarification_preserve_scope(self):
        for model in (Local(), ModelChoosingDifficulty()):
            with self.subTest(model=model.mode):
                agent = SongAgent(self.catalog, model)
                direct = agent.run("히어로 드럼 어려운 부분")
                self.assertEqual(direct["mode"], "score_section")
                self.assertEqual([song["id"] for song in direct["song_scores"]], ["hero"])
                self.assertEqual([source["id"] for source in direct["sources"]], ["hero"])
                self.assertIn("33마디", direct["answer"])
                self.assertIn("18타", direct["answer"])
                self.assertNotIn("비교", direct["answer"])
                clarification = agent.run("히어로 어려운 부분")
                self.assertIn("〈히어로〉 · LUCY", clarification["answer"])
                self.assertIn("어려운 구간", clarification["answer"])
                self.assertFalse(clarification["sources"])
                choices = {option["label"]: option["question"] for option in clarification["question_options"]}
                self.assertTrue(all("LUCY 〈히어로〉" in title and "어려운 부분" in title for title in choices.values()))
                self.assertEqual(agent.run(choices["드럼"])["sources"], direct["sources"])

    def test_artist_recommendations_keep_their_direction(self):
        agent = SongAgent(self.catalog, Local())
        for difficulty, expected in (("쉬운", ["letter", "voyage"]), ("어려운", ["voyage", "letter"])):
            result = agent.run(f"유다밴 드럼 {difficulty} 곡 추천")
            self.assertEqual([song["id"] for song in result["song_scores"]], expected)
        direct = self.catalog.run_tool("LUCY 드럼 쉬운 곡", Local(), "search_score_difficulty",
                                       {"artist": "유다밴", "part": "drums", "order": "hard"})
        self.assertEqual([song["id"] for song in direct["song_scores"]], ["voyage", "letter"])

    def test_difficulty_titles_are_not_matched_inside_other_words(self):
        songs = self.catalog.list_songs()
        for question in ("나의히어로 드럼 어려운 부분", "히어로물 드럼 어려운 부분", "드럼 시작 어려운 부분"):
            self.assertEqual(score_title_candidates(question, songs), [])


if __name__ == "__main__":
    unittest.main()
