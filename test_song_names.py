import json
import unittest
from unittest.mock import Mock, patch

from song_agent import SongAgent, planned_calls
from song_catalog import SongCatalog
from song_score_search import score_title_candidates


class SongNameTests(unittest.TestCase):
    def setUp(self):
        self.catalog = SongCatalog(Mock())
        self.page = {"id": "page", "title": "한 페이지가 될 수 있게", "artist": "DAY6"}
        self.songs = [
            self.page,
            {"id": "other", "title": "빨간피터", "artist": "쏜애플"},
            {"id": "long", "title": "나에게로 떠나는 여행", "artist": "버즈"},
            {"id": "short", "title": "여행", "artist": "볼빨간사춘기"},
            {"id": "english", "title": "A + B", "artist": "My Band"},
        ]
        self.catalog.list_songs = Mock(return_value=self.songs)

    def test_track_intent_discards_unrequested_solo_and_instrument(self):
        args = {"song": "Blueming", "artist": "아이유", "part": "drums",
                "focus": "location", "plan": ["search_score_solo"]}
        call = {"function": {"name": "search_score_solo", "arguments": json.dumps(args)}}
        _, tool, query = planned_calls([call], "TRACK")[0]
        self.assertEqual(tool, "search_song_text")
        self.assertEqual(query, {"song": "Blueming", "artist": "아이유", "plan": [tool]})

    def test_agent_and_offline_match_same_song_despite_spacing(self):
        for question in ("한페이지가될수있게 보컬 난이도", "DAY6 한 페이지가될수있게의 최고음",
                         "한 페이 지가될 수 있게 보컬 난이도", "한 페이지가 될 수 있게 보컬 난이도"):
            with self.subTest(question=question):
                self.assertEqual(self.catalog.mentioned_songs(question), [self.page])
                self.assertEqual(score_title_candidates(question, self.songs), [self.page])

    def test_compared_titles_keep_both_sides_of_a_korean_conjunction(self):
        for suffix in ("랑", "이랑", "과", "와", "하고"):
            names = self.catalog.mentioned_songs(f"한 페이지가 될 수 있게{suffix} 빨간피터 드럼 비교")
            self.assertEqual(names, self.songs[:2])

    def test_titles_still_have_outer_boundaries_and_literal_punctuation(self):
        self.assertEqual(self.catalog.mentioned_artists("myband a+b 보컬 난이도"), ["My Band"])
        self.assertEqual(self.catalog.mentioned_songs("MY BAND a+b 보컬 난이도"), [self.songs[4]])
        for question in ("낯선한페이지가될수있게 보컬 난이도", "한페이지가될수있게끔 보컬 난이도", "aaab 드럼 난이도"):
            self.assertEqual(self.catalog.mentioned_songs(question), [])
            self.assertEqual(score_title_candidates(question, self.songs), [])

    def test_long_title_consumes_only_embedded_shorter_title(self):
        self.assertEqual(self.catalog.mentioned_songs("나에게로 떠나는 여행 보컬 난이도"), [self.songs[2]])
        self.assertEqual(self.catalog.mentioned_songs("나에게로떠나는여행, 여행 비교"), self.songs[2:4])

    @patch("song_catalog.find_difficulty")
    def test_model_omitting_song_stays_within_named_title(self, difficulty):
        difficulty.return_value = {"mode": "score_section", "insufficient": False,
                                   "answer": "해당 보컬 악보를 확인했어요. [1]", "song_scores": [self.page],
                                   "sources": [{**self.page, "label": "[1] 보컬 악보"}]}
        model = Mock(mode="raon")
        model.generate.return_value = "PART"
        model.select_song_tools.side_effect = [
            {"tool_calls": [{"id": "c", "function": {"name": "search_score_difficulty",
                                                       "arguments": json.dumps({"part": "vocals", "order": "hard"})}}]},
            {"content": "보컬 악보를 확인했어요. [1]"},
        ]
        result = SongAgent(self.catalog, model).run("한페이지가될수있게 보컬 난이도")
        self.assertEqual(difficulty.call_args.args[2], [self.page])
        self.assertTrue(difficulty.call_args.kwargs["title_scoped"])
        self.assertEqual([source["id"] for source in result["sources"]], ["page"])


    def test_comparison_retries_title_spelling_without_losing_the_selected_section(self):
        self.songs.extend({"id": str(i), "title": "Song " + str(i), "artist": "Band"} for i in range(85))
        self.songs.append({"id": "blue", "title": "Blueming", "artist": "아이유"})
        model = Mock(mode="raon")
        def lookup(title, section):
            return {"tool_calls":[{"id":title,"function":{"name":"search_similar_progressions",
                    "arguments":json.dumps({"song":title,"section":section})}}]}
        model.select_song_tools.side_effect = [lookup("블루밍","chorus"),lookup("Blueming","whole")]
        self.catalog.run_tool = Mock(side_effect=[
            {"mode":"song_catalog","answer":"표기 확인 필요","insufficient":True,"sources":[],"song_scores":[]},
            {"mode":"similar_progressions","answer":"비교 결과 없음","insufficient":True,"sources":[],"song_scores":[]}])
        result = SongAgent(self.catalog,model).run("블루밍 후렴 코드진행과 비슷한 곡")
        hints = json.loads(model.select_song_tools.call_args.args[0][-3]["content"])
        self.assertIn("Blueming",hints["spelling_hints"])
        self.assertEqual(self.catalog.run_tool.call_args.args[-1],{"song":"Blueming","section":"chorus"})
        self.assertEqual(result["answer"],"비교 결과 없음")
