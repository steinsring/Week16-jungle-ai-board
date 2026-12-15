import json
import os
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from database import SCHEMA
from song_catalog import MIN_SIMILARITY, MODEL_ID, SongCatalog, public_description, review_passages
from song_evidence import EvidenceBook


@patch.dict(os.environ, {"SONG_SOURCE_BASE_URL": "https://score.example"})
class SongTextTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.catalog = SongCatalog(SimpleNamespace(connection=lambda: self.db))
        self.description = (
            "오랜 이별을 이야기하는 곡입니다. SCORE 악보에서는 기타가 3마디에 등장합니다.\n"
            "[악보 보기](https://score.example/id)\n[소개](https://public.example/scores)"
        )
        self.lyrics = [{"language": "ko", "text": "SCORE 악보"}]
        self.db.execute("INSERT INTO songs VALUES ('s','SCORE 악보','SCORE',?,?,?,'','','')",
                        (self.description, "SCORE 합주판", json.dumps(self.lyrics)))
        self.db.executemany(
            """INSERT INTO song_chunks(song_id,source,language,position,text,model,embedding)
               VALUES ('s','lyrics',?,?,?,?,zeroblob(1536))""",
            [("ko", p, f"가사{p}", MODEL_ID) for p in range(1, 8)] + [("en", 8, "translation", MODEL_ID)],
        )
        self.scores = {"s": {
            "description": {"source": "description", "position": 1, "text": self.description, "score": .95},
            "lyrics": {"source": "lyrics", "position": 4, "text": "가사4", "score": .94},
        }}

    def test_reviewer_ranks_only_verified_passages_for_interpreted_topic(self):
        rows = [{"song_id": key, "title": key, "artist": "가수", "source": "description", "text": text}
                for key, text in [("a", "발매 직후 정상"), ("b", "활동 종료 후\n차트에 진입"),
                                  ("c", "몇 달 뒤 정상")]]
        scores = [{"id": row["song_id"]} for row in rows]

        def generate(instructions, data, **kwargs):
            self.assertEqual(data["검색 주제와 조건"], "뒤늦게 인기 얻은 곡")
            return json.dumps({"matches": [{"id": 2, "quote": "활동 종료 후 차트에 진입"},
                                           {"id": 1, "quote": "없는 근거"}, {"id": 0, "quote": "정상"},
                                           {"id": 3, "quote": "몇 달 뒤 정상"}]})

        chosen, ranking = review_passages(SimpleNamespace(generate=generate), "뒤늦게 인기 얻은 곡", rows, scores)
        self.assertEqual(chosen, [{**rows[1], "text": "활동 종료 후 차트에 진입"}])
        self.assertEqual(ranking, [scores[1], scores[2]])
        empty = SimpleNamespace(generate=lambda *_, **kwargs: '{"matches":[]}')
        self.assertEqual(review_passages(empty, "다른 주제", rows, scores), ([], []))

    def test_keyword_restricts_passages_before_vector_ranking(self):
        self.assertEqual(self.catalog.score_songs("질문", keyword="없는 단어"), {})

    def query(self, **kwargs):
        with patch.object(self.catalog, "score_songs", return_value=self.scores):
            return self.catalog.run_tool("곡의 주제가 궁금해", SimpleNamespace(mode="test"), "search_song_text",
                                         {"song": "s", **kwargs})

    def test_read_only_cleanup_protects_credits_lyrics_and_unrelated_links(self):
        song = self.catalog.get_song("s")
        self.assertEqual((song["title"], song["artist"], song["lyrics"]), ("SCORE 악보", "SCORE", self.lyrics))
        self.assertNotIn("SCORE", song["description"] + song["summary"])
        self.assertNotIn("score.example", song["description"])
        self.assertIn("[소개](https://public.example/scores)", song["description"])
        self.assertEqual(self.db.execute("SELECT description FROM songs").fetchone()[0], self.description)

    @patch.dict(os.environ, {"SONG_SOURCE_ALIASES": " 악보집, X+Y, "})
    def test_optional_aliases_are_literal_and_case_insensitive(self):
        self.assertEqual(public_description("악보집 공식 안내"), "공식 안내")
        self.assertEqual(public_description("악보집의 기타 악보"), "이 기타 악보")
        self.assertEqual(public_description(".x+y 파일"), "악보 파일")
        self.assertEqual(public_description("XYY 파일"), "XYY 파일")

    @patch.dict(os.environ, {"SONG_SOURCE_BASE_URL": "", "SONG_SOURCE_ALIASES": ""})
    def test_unconfigured_source_does_not_match_generic_text(self):
        sentence = "공식 합주판 가사와 악보 파일"
        self.assertEqual(public_description(sentence), sentence)

    @patch("song_catalog.timed_lyric_passage", return_value={"clip": {"score_id": "v"}, "label_suffix": "위치"})
    def test_separate_story_and_tips_expand_short_lyrics_without_moving_playback(self, align):
        result = self.query()
        sources = EvidenceBook().add("a", "search_song_text", result)["sources"]
        self.assertEqual(len(sources), 2)
        story, lyrics = (source["facts"] for source in sources)
        self.assertIn("이별", story["곡 소개"])
        self.assertNotIn("기타", story["곡 소개"])
        self.assertNotIn("기타", str(story))
        self.assertNotIn("SCORE", str(story))
        self.assertNotIn("https", str(story))
        self.assertEqual(lyrics["앞뒤 문맥"], "\n".join(f"가사{p}" for p in range(1, 8)))
        self.assertIn("1–7", sources[1]["label"])
        align.assert_called_once_with(self.catalog.database, "s", "가사4")
        self.assertEqual(result["sources"][1]["clip"], {"score_id": "v"})

    def test_no_unrequested_or_below_threshold_sources(self):
        result = self.query(source="description")
        self.assertEqual([r["section"] for r in result["sources"]], ["description"])
        self.assertIn("기타", result["evidence"][0]["text"])
        self.scores["s"]["lyrics"]["score"] = MIN_SIMILARITY - .01
        self.assertEqual([r["section"] for r in self.query()["sources"]], ["description"])
        self.assertTrue(self.query(source="lyrics")["insufficient"])
