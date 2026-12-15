import os
import sqlite3
import unittest
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from database import SCHEMA, Database
from score_analysis import ANALYSIS_VERSION, pack
from score_phrases import fetch_score_marks
from score_video import load_score_clip
from song_catalog import SongCatalog
from song_source import SongSource
from song_tools import SongTools


BASE_URL = "https://score-fixture.example.test"
MARKS = (
    ("1", "Intro", 17.780),
    ("22", "Pre-Chorus 1", 75.680),
    ("26", "Chorus 1", 86.713),
    ("34", "Violin Solo", 108.780),
    ("54", "Chorus 2", 163.946),
    ("62", "Outro", 186.046),
)


class FixtureDatabase(Database):
    def __init__(self):
        self.store = sqlite3.connect(":memory:")
        self.store.row_factory = sqlite3.Row
        self.store.executescript(SCHEMA)
        self.store.executemany(
            """INSERT INTO songs VALUES (?, ?, 'LUCY', '', '', '[]', '', '', '')""",
            [("hero", "히어로"), ("unscored", "판본 없는 곡")],
        )
        self.store.execute(
            """INSERT INTO score_models VALUES
               ('hero', 'hero-edition', 'hero-model', 'hero-sha', '밴드 합주 편곡', 2)"""
        )
        timeline = [
            {"label": bar, "quarters": 4, "beat_quarters": 1, "seconds": 4, "segments": [(0, 0, 60)]}
            for bar, _, _ in MARKS
        ]
        self.store.execute(
            """INSERT INTO score_analyses VALUES ('hero', 'hero-edition', ?, '[]', ?, ?)""",
            (ANALYSIS_VERSION, pack(timeline), pack([])),
        )

    @contextmanager
    def connection(self):
        yield self.store


class LocalModel:
    mode = "local"


class SongSectionTimelineTests(unittest.TestCase):
    def setUp(self):
        self.database = FixtureDatabase()
        self.addCleanup(self.database.store.close)
        self.catalog = SongCatalog(self.database)
        self.addCleanup(fetch_score_marks.cache_clear)
        fixtures = ExitStack()
        self.addCleanup(fixtures.close)
        fixtures.enter_context(patch.dict(os.environ, {"SONG_SOURCE_BASE_URL": BASE_URL}))
        model = {
            "partList": [{"id": "vocal", "instrument": "vocals"}],
            "parts": [{
                "id": "vocal",
                "measures": [
                    {"events": [{"type": "direction", "offset": 0, "directionTypes": [
                        {"type": "rehearsal", "value": label},
                    ]}]}
                    for _, label, _ in MARKS
                ],
            }],
        }
        self.fetch_model = fixtures.enter_context(patch.object(SongSource, "fetch_score_model", return_value=model))
        video = {
            "videoId": "assembly-video",
            "timetable": {
                "identity": {
                    "scoreId": "hero-edition",
                    "modelId": "hero-model",
                    "sourceModelSha256": "hero-sha",
                    "recording": {"id": "assembly-video"},
                },
                "points": [
                    {"targetId": f"visit-{i}-source-{i}|beat:0", "scoreSeconds": i * 4,
                     "videoSeconds": start}
                    for i, (_, _, start) in enumerate(MARKS)
                ],
            },
        }
        self.fetch_video = fixtures.enter_context(patch.object(SongSource, "fetch_score_video", return_value=video))

    def intro_result(self):
        tools = SongTools(self.catalog, LocalModel())
        reply = tools.call("search_score_section", {"song": "hero", "section": "intro"}, origin="mcp")
        self.assertTrue(reply["ok"], reply)
        return reply["data"]

    def test_intro_prefers_explicit_marker_over_first_bar(self):
        bars = self.fetch_model.return_value["parts"][0]["measures"]
        bars[0]["events"] = []
        bars[1]["events"][0]["directionTypes"] = [{"type": "words", "value": "[전주]"}]
        source = self.intro_result()["sources"][0]
        self.assertIn("악보 구간 표기 · [전주] · 22마디 1박", source["label"])
        video = load_score_clip(self.database, SongSource(BASE_URL), "hero", source["clip"])
        self.assertEqual(video["clip"]["playback_start"], 75.68)

    def test_unmarked_intro_starts_at_first_beat_without_a_guessed_end(self):
        self.fetch_model.return_value["parts"][0]["measures"][0]["events"] = []
        self.fetch_video.return_value["timetable"]["points"][0]["videoSeconds"] = 0
        with patch("song_score_sections.fetch_vocal_refrains") as repeats:
            result = self.intro_result()
            repeats.assert_not_called()
        self.assertFalse(result["insufficient"])
        source = result["sources"][0]
        self.assertEqual(source["label"], "[1] 악보 시작 · 1마디 1박")
        self.assertEqual(source["clip"]["spans"], [{"start": {"bar": 0, "q": 0}}])
        video = load_score_clip(self.database, SongSource(BASE_URL), "hero", source["clip"])
        self.assertEqual(video["clip"]["playback_start"], 0)
        self.assertIsNone(video["clip"]["end"])

    def test_intro_needs_a_valid_score_start(self):
        self.database.store.execute("UPDATE score_analyses SET timeline = ?", (pack([]),))
        result = self.intro_result()
        self.assertTrue(result["insufficient"])
        self.assertFalse(result["sources"])

    def test_chorus_and_highlight_start_on_chorus_in_score_and_video(self):
        for question in ("히어로 코러스", "히어로 하이라이트"):
            with self.subTest(question=question):
                result = self.catalog.ask(question, LocalModel())
                self.assertEqual(result["mode"], "score_section")
                self.assertFalse(result["insufficient"])
                self.assertIn("26", result["answer"])
                source = result["sources"][0]
                self.assertEqual(source["id"], "hero")
                spans = source["clip"]["spans"]
                self.assertEqual((spans[0]["start"]["bar"], spans[0]["start"]["q"]), (2, 0))
                self.assertNotIn("end", spans[0])

                video = load_score_clip(self.database, SongSource(BASE_URL), "hero", source["clip"])
                clip = video["clip"]
                self.assertEqual(video["video_id"], "assembly-video")
                self.assertEqual((clip["start"], clip["playback_start"], clip["bar_label"]), (86.713, 86.713, "26"))
                self.assertIsNone(clip.get("end"))

    def test_known_song_without_score_returns_no_evidence(self):
        result = self.catalog.ask("판본 없는 곡 코러스", LocalModel())
        self.assertEqual(result["mode"], "score_section")
        self.assertTrue(result["insufficient"])
        self.assertFalse(result["sources"])
        self.fetch_model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
