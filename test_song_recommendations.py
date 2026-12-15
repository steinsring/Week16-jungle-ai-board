import json
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from database import SCHEMA
from score_analysis import analyze_model
from score_vectors import encode_bars, store_model
from song_catalog import SongCatalog
from song_embeddings import DIMENSIONS, MODEL_ID
from song_recommendations import compare_vocal_difficulty, find_recommendations, rating


def vector(score):
    value = np.zeros(DIMENSIONS, dtype="<f4")
    value[0], value[1] = score, (1 - score ** 2) ** .5
    return value


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.catalog = SongCatalog(SimpleNamespace(connection=lambda: self.db))
        self.catalog.embeddings = Mock()
        self.catalog.embeddings.embed.return_value = [vector(1)]

    def chunk(self, song, text, position, score, source="description"):
        self.db.execute("""INSERT INTO song_chunks(song_id,source,position,language,text,model,embedding)
            VALUES(?,?,?,'ko',?,?,?)""", (song, source, position, text, MODEL_ID, vector(score).tobytes()))

    def track(self, song, text, grade=3, octave=4, score=.8, tempo=120):
        description = text
        if grade:
            description += f"\n### 보컬\n난이도: {grade}/10\n\n음색을 담백하게 유지해요.\n### 드럼\n난이도: 9/10"
        self.db.execute("INSERT INTO songs VALUES (?, '동명곡', ?, ?, '', '[]', '', '', '')",
                        (song, "가수" + song, description))
        self.chunk(song, text, 1, score)
        if octave is None:
            return
        bars = [{"number": i, "events": [
            {"type": "note", "offset": j * 4, "duration": 4, "pitch": {"step": step, "octave": octv}}
            for j in range(4)]} for i, (step, octv) in enumerate((("C", 4), ("C", 4), ("A", octave)), 1)]
        model = {"defaults": {"divisions": 4, "tempo": tempo}, "parts": [{"id": "v", "measures": bars}]}
        ref = {"song_id": song, "score_id": "score" + song, "model_sha": "sha", "model_id": "v", "title": "보컬",
               "parts": [{"id": "v", "instrument": "vocals", "name": "보컬"}]}
        store_model(self.catalog.database, ref, encode_bars(model, ref), analyze_model(model, ref))

    def search(self, query, order="easy", songs=None):
        scope = self.catalog.list_songs() if songs is None else songs
        return find_recommendations(self.catalog, scope, query, "vocals", order)

    def test_language_restriction_uses_original_lyrics_before_ranking(self):
        self.track("foreign", "잔잔한 노래", grade=1)
        self.track("ko", "잔잔한 노래", grade=3)
        self.track("unknown", "잔잔한 노래", grade=2)
        for song, text in [("foreign", "[가수 이름]\nEine Melodie (아이네 멜로디)"),
                           ("ko", "[Verse]\n한국어로 부른 노래\n작은 노래\n" + "One more time\n" * 8)]:
            self.db.execute("UPDATE songs SET lyrics=? WHERE id=?",
                            (json.dumps([{"language": "und", "text": text}]), song))
        result = self.catalog.run_tool("한국곡으로", SimpleNamespace(mode="test"), "search_song_recommendations",
                                       {"query": "잔잔한", "order": "easy", "part": "vocals", "language": "ko"})
        self.assertEqual([item["id"] for item in result["song_scores"]], ["ko"])
        self.assertIn("한국어", result["evidence"][0]["data"]["가창 언어"])
        self.db.execute("UPDATE songs SET lyrics='[]'")
        result = self.catalog.run_tool("한국곡으로", SimpleNamespace(mode="test"), "search_song_recommendations",
                                       {"query": "잔잔한", "order": "easy", "part": "vocals", "language": "ko"})
        self.assertTrue(result["insufficient"])
        self.assertFalse(result["song_scores"])

    def test_intersection_before_ranking_and_only_the_winner_is_cited(self):
        self.track("a", "잔잔한 분위기입니다.")
        self.track("b", "잔잔한 소리가 이어집니다.", octave=5, score=.95)
        self.track("c", "잔잔한 분위기예요.", 8, score=.99)
        self.track("d", "신나는 노래입니다.", 1, score=1)
        self.track("e", "잔잔한 사운드입니다.", 1, octave=None)
        self.chunk("a", "잔잔한 기타 선율이 흘러요.", 2, .88)
        self.chunk("d", "잔잔한 마음으로", 1, 1, "lyrics")
        for query in ("잔잔한 분위기", "잔잔한 노래", "잔잔함", "잔잔하고", "잔잔", "보컬이 부르기 편한 잔잔한 노래"):
            with self.subTest(query=query):
                r = self.search(query)
                self.assertEqual([s["id"] for s in r["song_scores"]], ["a", "b"])
                source, = r["sources"]
                self.assertEqual(source["id"], "a")
                self.assertEqual(source["clip"]["score_id"], "scorea")
                self.assertIn("문단 2", source["label"])
                facts = r["evidence"][0]["data"]
                self.assertEqual(facts["보컬 해설"], "음색을 담백하게 유지해요.")
                self.assertEqual(facts["곡 설명의 파트 난이도"], "3/10")
                self.assertEqual(facts["악보 음역 폭(반음)"], 9)
                self.assertEqual(facts["그 구간 길이(초)"], 2)
                self.assertEqual(facts["곡 설명 근거"], "잔잔한 기타 선율이 흘러요.")
        self.assertEqual([s["id"] for s in self.search("잔잔한", "hard")["song_scores"]], ["c"])

    def test_equal_rating_and_span_distinguish_time_high_in_the_register(self):
        self.track("a", "몽환적인 곡입니다.", tempo=60)
        self.track("b", "몽환적인 곡입니다.", tempo=120)
        r = self.search("몽환적인")
        self.assertEqual([s["id"] for s in r["song_scores"]], ["b", "a"])
        self.assertEqual(self.search("몽환적인", songs=self.catalog.list_songs("가수a"))["sources"][0]["id"], "a")

    def test_scope_and_negation_are_not_replaced_by_nearby_vectors(self):
        self.track("a", "차분한 곡이 아닌 신나는 노래예요.", score=1)
        self.track("b", "차분한 곡이지만, 후렴에서는 강렬해져요.")
        self.track("c", "차분한 밤을 그린 노래입니다.")
        for result in (self.search("차분한", songs=self.catalog.list_songs()[:2]),
                       self.search("분위기 노래"), self.search("신비로운")):
            self.assertTrue(result["insufficient"])
            self.assertFalse(result["sources"])
            self.assertFalse(result["song_scores"])

    def test_missing_ratings_use_explicitly_labeled_relative_width(self):
        self.track("a", "경쾌한 멜로디.", grade=None)
        self.track("b", "경쾌한 느낌.", grade=None, octave=5)
        r = self.search("경쾌한")
        self.assertEqual([s["id"] for s in r["song_scores"]], ["a"])
        self.assertIn("중앙값", r["answer"])
        self.assertNotIn("/10", r["answer"])
        self.assertEqual(rating("### 드럼\n난이도: 1/10", "vocals"), (None, ""))

    def test_short_genre_is_not_dropped_from_multi_term_query(self):
        self.track("a", "청량한 팝 음악입니다.", grade=2)
        self.track("b", "청량한 록 음악입니다.", grade=4)
        result = self.search("청량한 록")
        self.assertEqual([s["id"] for s in result["song_scores"]], ["b"])

    def test_numbered_parts_keep_their_own_grade_comment_and_playback_position(self):
        text = ("신나는 밴드 사운드예요.\n"
                "### 일렉트릭 기타 1\n난이도: 8/10\n빠른 솔로가 나옵니다.\n"
                "### 일렉트릭 기타 2\n난이도: 2/10\n리듬 반주가 이어집니다.")
        self.track("band", text, grade=None, octave=None)
        model = {"defaults": {"divisions": 4, "tempo": 120}, "parts": []}
        ref = {"song_id": "band", "score_id": "guitars", "model_sha": "sha", "model_id": "g",
               "title": "합주보", "parts": []}
        for number, offsets in [(1, [0]), (2, [0, 2, 4, 6])]:
            staff = f"g{number}"
            notes = [{"type": "note", "offset": offset, "duration": 2, "pitch": {"step": "C", "octave": 4}}
                     for offset in offsets]
            model["parts"].append({"id": staff, "measures": [{"number": 1, "events": notes}]})
            ref["parts"].append({"id": staff, "name": f"Electric Guitar {number}", "instrument": "guitar"})
        store_model(self.catalog.database, ref, encode_bars(model, ref), analyze_model(model, ref))
        for order, number, grade, note in [("easy", 2, 2, "리듬 반주가 이어집니다."),
                                           ("hard", 1, 8, "빠른 솔로가 나옵니다.")]:
            result = find_recommendations(self.catalog, self.catalog.list_songs(), "신나는", "guitar", order)
            source, = result["sources"]
            facts = result["evidence"][0]["data"]
            self.assertEqual(facts["곡 설명의 파트 난이도"], f"{grade}/10")
            self.assertEqual(facts[f"일렉트릭 기타 {number} 해설"], note)
            self.assertIn(f"일렉트릭 기타 {number} 악보", source["label"])
            self.assertEqual(source["clip"]["spans"][0]["start"]["part_id"], f"g{number}")

    def test_rating_never_crosses_staff_number_or_guitar_type(self):
        description = "### 어쿠스틱 기타 2\n난이도: 4/10\n### 키보드 2\n난이도: 3/10"
        self.assertEqual(rating(description, "guitar", "Acoustic Guitar 2")[0], 4)
        self.assertIsNone(rating(description, "guitar", "Electric Guitar 2")[0])
        self.assertIsNone(rating(description, "guitar", "Acoustic Guitar 1")[0])
        self.assertEqual(rating(description, "piano", "Piano 2")[0], 3)
        self.assertIsNone(rating(description, "piano", "Piano 1")[0])
        self.assertIsNone(rating(description * 2, "piano", "Piano 2")[0])


    def test_reference_vocal_comparison_requires_both_measures_and_preserves_pair(self):
        self.track("reference", "기준곡.", grade=None, tempo=120)
        self.track("longer", "비교곡.", grade=None, octave=5, tempo=60)
        self.track("same-span", "동일 음역 폭.", grade=None, tempo=60)
        self.track("shorter", "더 넓지만 짧은 구간.", grade=None, octave=5, tempo=160)
        songs = self.catalog.list_songs()
        base = self.catalog.list_songs("가수reference")
        result = compare_vocal_difficulty(self.catalog.database, base, songs, "hard")
        self.assertEqual([s["id"] for s in result["sources"]], ["longer","reference"])
        a, b = result["comparison"]["pairs"][0]
        self.assertEqual((a["id"],b["id"]), ("reference","longer"))
        self.assertGreater(b["duration"],a["duration"])
        self.assertGreater(b["width"],a["width"])
        self.assertTrue(compare_vocal_difficulty(self.catalog.database, base, songs, "easy")["insufficient"])

    def test_review_only_accepts_returned_ids_and_keeps_artist_and_part_filters(self):
        self.track("a", "나직하게 이어지는 기타 반주.", grade=2)
        self.track("b", "고요한 노래.", grade=9)
        self.track("c", "다른 아티스트.", grade=3)
        model = Mock(mode="raon")
        model.generate.side_effect = ["TEXT", "[1,1,2,0,-1,true]"]
        result = find_recommendations(self.catalog, self.catalog.list_songs("가수a"),
                                      "차분한", "vocals", "easy", models=model)
        self.assertEqual([s["id"] for s in result["song_scores"]], ["a"])
        self.assertEqual(len(model.generate.call_args.args[1]["후보"]), 1)

    @patch("song_recommendations.rhythm_rates")
    def test_texture_needs_rate_and_accompaniment_and_tempo(self, rates):
        self.track("a", "기타가 이어진다.",tempo=70)
        self.track("b", "건반이 이어진다.",tempo=100)
        self.track("c", "드럼이 이어진다.",tempo=120)
        rates.side_effect = lambda conn,k,*args: {"a":(1,2),"b":(2,4),"c":(3,5)}[k]
        model = Mock(mode="raon")
        model.generate.return_value = "SPARSE"
        result = find_recommendations(self.catalog, self.catalog.list_songs(), "잔잔한", "vocals", "easy", models=model)
        self.assertEqual([s["id"] for s in result["song_scores"]], ["a"])
        self.assertIn("분위기 판단",result["evidence"][0]["data"])
        self.assertNotIn("곡 설명에 ‘",result["answer"])
        rates.side_effect = lambda conn,k,*args: {"a":(1,6),"b":(2,4),"c":(3,5)}[k]
        self.assertTrue(find_recommendations(self.catalog, self.catalog.list_songs(), "잔잔한",
                                            "vocals","easy",models=model)["insufficient"])


if __name__ == "__main__":
    unittest.main()
