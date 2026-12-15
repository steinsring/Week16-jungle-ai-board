import json
import unittest
from unittest.mock import Mock

from song_agent import SongAgent
from song_catalog import SongCatalog
from song_tools import RECOMMENDATIONS


SONG = {"id": "song", "title": "항해", "artist": "유다빈밴드"}
EASY = {"part": "vocals", "order": "easy"}
REQUEST = {**EASY, "query": "잔잔한"}
QUESTION = "보컬이 부르기 편한 잔잔한 노래"
DIFFICULTY = "search_score_difficulty"


def call(i, tool, **args):
    return {"tool_calls": [{"id": str(i), "function": {"name": tool, "arguments": json.dumps(args)}}]}


class RecommendationScopeTests(unittest.TestCase):
    def setUp(self):
        self.catalog = SongCatalog(Mock())
        self.catalog.list_songs = Mock(return_value=[SONG])
        self.model = Mock(mode="raon")
        self.agent = SongAgent(self.catalog, self.model)
        self.hit = {"insufficient": False, "mode": "score", "song_scores": [SONG],
                    "answer": "곡 설명과 보컬 악보를 대조했어요. [1]",
                    "sources": [{"id": SONG["id"], "title": SONG["title"], "label": "[1] 곡 설명과 보컬 악보"}]}

    def test_recommendation_combines_both_filters_without_explicit_catalog_scope(self):
        self.catalog.run_tool = Mock(return_value=self.hit)
        self.model.select_song_tools.side_effect = [
            call(1, RECOMMENDATIONS, plan=[RECOMMENDATIONS, "search_song_text", DIFFICULTY], **REQUEST),
            {"content": self.hit["answer"]}]
        result = self.agent.run(QUESTION)
        self.catalog.run_tool.assert_called_once_with(QUESTION, self.model, RECOMMENDATIONS, REQUEST)
        self.assertEqual(result["used_tools"], [RECOMMENDATIONS])
        self.assertTrue(result["steps"][0]["cited"])
        self.assertEqual(result["steps"][0]["query"], REQUEST)
        self.assertEqual(self.model.select_song_tools.call_args.args[1], [])

    def test_language_only_edit_keeps_exact_previous_filters(self):
        from chat import chat_turn
        self.catalog.run_tool = Mock(return_value=self.hit)
        self.model.generate.return_value = '{"task":"music","language":"ko","language_only":true}'
        self.model.select_song_tools.return_value = {"content": self.hit["answer"]}
        last = {"question": QUESTION, "answer": "첫 추천", "songs": ["song"],
                "recommendation": {**REQUEST, "language": "any"}}
        result = chat_turn(None, self.agent, "한국곡으로 추천해줘", [last], [])
        self.assertEqual(result["steps"][0]["query"], {**REQUEST, "language": "ko"})
        self.assertEqual(last["recommendation"]["language"], "any")

    def test_artist_is_preserved_even_when_omitted_by_model(self):
        self.catalog.run_tool = Mock(return_value=self.hit)
        self.model.select_song_tools.side_effect = [call(1, RECOMMENDATIONS, **REQUEST), {"content": self.hit["answer"]}]
        self.agent.run("유다밴 중에서 부르기 편하고 잔잔한 곡")
        self.assertEqual(self.catalog.run_tool.call_args.args[-1], {**REQUEST, "artist": SONG["artist"]})

    def test_missing_scope_offers_repair_and_replaces_incomplete_plan(self):
        self.catalog.run_tool = Mock(return_value=self.hit)
        self.model.select_song_tools.side_effect = [
            call(1, DIFFICULTY, plan=[DIFFICULTY], **EASY),
            call(2, RECOMMENDATIONS, **REQUEST), {"content": self.hit["answer"]}]
        result = self.agent.run(QUESTION)
        repair = self.model.select_song_tools.call_args_list[1]
        tools = {row["function"]["name"]: row["function"]["parameters"] for row in repair.args[1]}
        self.assertEqual(set(tools), {"resolve_songs", DIFFICULTY, RECOMMENDATIONS})
        self.assertIn("scope", tools[DIFFICULTY]["required"])
        self.assertEqual(result["answer_origin"], "generated")
        self.assertEqual(result["used_tools"], [RECOMMENDATIONS])
        self.assertEqual(result["steps"][0]["error"]["code"], "missing_scope")
        self.assertEqual(result["answer"], self.hit["answer"])

    def test_repeated_unscoped_call_stops_and_never_prints_tool_errors(self):
        self.model.select_song_tools.side_effect = [
            call(1, DIFFICULTY, **EASY), call(2, DIFFICULTY, **EASY), {"content": ""}]
        result = self.agent.run(QUESTION)
        self.assertEqual([s["error"]["code"] for s in result["steps"]], ["missing_scope", "repeated_tool"])
        self.assertEqual(result["answer_origin"], "clarification")
        self.assertNotIn(DIFFICULTY, result["answer"])
        self.assertNotIn("scope", result["answer"])
        self.assertEqual(self.catalog.database.record_tool_call.call_count, 2)

    def test_unresolved_and_named_songs_never_expand_to_recommendations(self):
        for question, lookup in [("없는곡 보컬 난이도", True), ("항해 보컬 난이도", False)]:
            with self.subTest(question=question):
                calls = [call(1, "resolve_songs", name="없는곡")] if lookup else []
                self.model.select_song_tools.side_effect = [
                    *calls, call(2, RECOMMENDATIONS, **REQUEST), {"content": ""}]
                result = self.agent.run(question)
                self.assertEqual(result["steps"][-1]["error"]["code"], "missing_scope")
                self.assertNotIn(RECOMMENDATIONS, result["used_tools"])
                self.assertFalse(result["sources"])

    def test_plain_catalog_comparison_accepts_explicit_scope_and_empty_title(self):
        self.catalog.run_tool = Mock(return_value=self.hit)
        self.model.select_song_tools.side_effect = [
            call(1, DIFFICULTY, song="", scope="catalog", artist="", **EASY), {"content": self.hit["answer"]}]
        self.agent.run("부르기 쉬운 곡 추천")
        self.assertEqual(self.catalog.run_tool.call_args.args[-1], {**EASY, "scope": "catalog"})

    def test_same_filters_survive_one_optional_rephrasing(self):
        missing = {"insufficient": True, "mode": "score", "answer": "근거 부족", "sources": [], "song_scores": []}
        self.catalog.run_tool = Mock(side_effect=[missing, self.hit])
        self.model.select_song_tools.side_effect = [
            call(1, RECOMMENDATIONS, artist=SONG["artist"], **REQUEST),
            call(2, RECOMMENDATIONS, query="차분한", part="drums", order="hard"), {"content": self.hit["answer"]}]
        result = self.agent.run(QUESTION)
        self.assertEqual(self.catalog.run_tool.call_args.args[-1],
                         {**EASY, "query": "차분한", "artist": SONG["artist"]})
        self.assertEqual(result["answer_origin"], "generated")
        self.assertEqual([step["cited"] for step in result["steps"]], [False, True])

    def test_no_matching_mood_prevents_falling_back_to_unrelated_song(self):
        self.catalog.run_tool = Mock(return_value={"insufficient": True, "mode": "score",
                                     "answer": "근거 부족", "sources": [], "song_scores": []})
        self.model.select_song_tools.side_effect = [
            call(1, RECOMMENDATIONS, **REQUEST), call(2, DIFFICULTY, scope="catalog", **EASY)]
        result = self.agent.run(QUESTION)
        self.assertEqual(result["answer"], "근거 부족")
        self.assertEqual(result["used_tools"], [RECOMMENDATIONS])
        self.assertEqual(self.catalog.run_tool.call_count, 1)

    def test_mcp_validates_required_fields(self):
        self.catalog.run_tool = Mock(return_value=self.hit)
        for key in REQUEST:
            args = {k: v for k, v in REQUEST.items() if k != key}
            result = self.agent.tools.call(RECOMMENDATIONS, args, origin="mcp")
            self.assertEqual(result["error"]["code"], "invalid_input")
        self.catalog.run_tool.assert_not_called()
        self.assertTrue(self.agent.tools.call(RECOMMENDATIONS, REQUEST, origin="mcp")["ok"])
