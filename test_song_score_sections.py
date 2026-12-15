import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from score_analysis import note_position, pack
from score_phrases import score_marks
from song_score_sections import find_score_section, section_candidates, section_request


def mark(label, bar):
    return {"label": label, "loc": note_position("p", bar, 0)}


class SongScoreSectionTests(unittest.TestCase):
    def test_routes_only_the_requested_kind_of_section(self):
        self.assertEqual(section_request("히어로 후렴구"), "chorus")
        self.assertEqual(section_request("히어로 클라이맥스"), "highlight")
        self.assertIsNone(section_request("히어로 프리코러스"))
        self.assertIsNone(section_request("Hero pre-chorus"))
        self.assertIsNone(section_request("‘코러스’가 들어가는 가사 찾아줘"))

    def test_plain_chorus_excludes_pre_and_post_chorus(self):
        marks = [mark("Pre-Chorus", 0), mark("Chorus 1", 1), mark("Post Chorus", 2), mark("Final Chorus", 3)]
        self.assertEqual([candidate["label"] for candidate in section_candidates(marks, "chorus")],
                         ["Chorus 1", "Final Chorus"])

    def test_score_recognizes_highlight_words_but_ignores_technique(self):
        directions = [{"type": "direction", "offset": i, "directionTypes": [{"type": "words", "value": label}]}
                      for i, label in enumerate(["Highlight", "let ring", "Final Chorus"])]
        model = {"parts": [{"id": "p", "measures": [{"events": directions}]}]}
        sections, _ = score_marks(model)
        self.assertEqual([mark["label"] for mark in sections], ["Highlight", "Final Chorus"])

    def test_prefers_explicit_highlight_from_another_edition(self):
        timeline = pack([{"label": str(i + 1), "quarters": 4, "beat_quarters": 1} for i in range(3)])
        connection = Mock()
        connection.execute.return_value.fetchall.return_value = [
            {"score_id": "first", "model_sha": "one", "timeline": timeline},
            {"score_id": "second", "model_sha": "two", "timeline": timeline},
        ]
        database = SimpleNamespace(connection=lambda: nullcontext(connection))
        song = {"id": "track", "title": "곡", "artist": "가수"}
        with patch.dict(os.environ, {"SONG_SOURCE_BASE_URL": "https://example.org"}), patch(
            "song_score_sections.fetch_score_marks",
            side_effect=[([mark("Chorus 1", 0)], []), ([mark("Highlight", 2)], [])],
        ):
            result = find_score_section(database, "곡 하이라이트", [song], "highlight")
        self.assertEqual(result["song_scores"], [song])
        self.assertFalse(result["insufficient"])
        self.assertEqual(result["sources"][0]["clip"], {"score_id": "second", "spans": [{"start": mark("Highlight", 2)["loc"]}]})
        self.assertIn("하이라이트 표기", result["answer"])


if __name__ == "__main__":
    unittest.main()
