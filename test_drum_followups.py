import json
import unittest

from song_agent import planned_calls


class DrumFollowUps(unittest.TestCase):
    def test_easy_recommendations_keep_their_catalog_scope_after_a_solo(self):
        calls = [{"function": {"name": "search_score_difficulty", "arguments": json.dumps({
            "scope": "catalog", "part": "drums", "artist": "유다빈밴드", "order": "hard",
        })}}]
        _, tool, args = planned_calls(calls, "EASY")[0]
        self.assertEqual(tool, "search_score_difficulty")
        self.assertEqual(args, {"scope": "catalog", "part": "drums", "artist": "유다빈밴드", "order": "easy"})

    def test_easy_part_replans_a_stale_solo_without_solo_only_fields(self):
        calls = [{"function": {"name": "search_score_solo", "arguments": json.dumps({
            "plan": ["search_score_solo"], "part": "drums", "song": "항해", "focus": "difficulty",
        })}}]
        _, tool, args = planned_calls(calls, "EASY")[0]
        self.assertEqual(tool, "search_score_difficulty")
        self.assertEqual(args, {"plan": [tool], "part": "drums", "song": "항해", "order": "easy"})
