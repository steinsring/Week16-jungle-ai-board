import unittest
from unittest.mock import Mock

from chat import chat_turn
from score_syllables import lyric_lead
from song_agent import SongAgent
from song_catalog import SongCatalog
from song_score_progressions import infer_triad


class MusicFollowupTests(unittest.TestCase):
    def test_unique_lyric_lead_only(self):
        def verse(key):
            return {"text": "가나다", "notes": [(0, 1, {"part_id": key, "bar": 3, "q": 1}, {})]}
        lyrics = [{"text":"가 나 다"}]
        self.assertEqual(lyric_lead([verse("reed")], lyrics), ("reed", {(3, 1)}))
        self.assertEqual(lyric_lead([verse("reed"), verse("strings")], lyrics), (None, set()))
        self.assertEqual(lyric_lead([verse("reed")], [{"text":"가나다라"}]), (None, set()))

    def test_chord_requires_complete_unambiguous_triad(self):
        chord = [(0, 2, p, p == 2) for p in (2, 6, 9)]
        chord.extend((2, 4, p, p == 4) for p in (4, 7, 11))
        self.assertEqual(infer_triad(chord, 0, 2), (2, "major"))
        self.assertEqual(infer_triad(chord, 2, 4), (4, "minor"))
        self.assertIsNone(infer_triad(chord, 0, 4))
        self.assertIsNone(infer_triad(chord[:2], 0, 2))
        self.assertIsNone(infer_triad([], 0, 2))

    def test_open_song_after_comparison_only_reads_that_song(self):
        model = Mock(mode="raon")
        model.generate.return_value = '{"task":"music","operation":"open_track"}'
        model.select_song_tools.return_value = {"content": "곡을 찾았어요. [1]"}
        catalog = SongCatalog(Mock())
        song = dict(id="Drowning", title="Drowning", artist="WOODZ")
        catalog.list_songs = Mock(return_value=[dict(song, aliases=["드라우닝"])])
        catalog.run_tool = Mock(return_value={"answer": "곡 소개", "sources": [dict(song, label="곡 소개")],
                "song_scores": [song], "mode": "raon", "insufficient": False})
        history = [dict(question="보컬이 비슷한 곡", answer="이전 비교", songs=["a", "b"],
                        comparison={"kind":"melody","pair":["a","b"]})]
        result = chat_turn(None, SongAgent(catalog,model), "드라우닝 노래 찾아줘", history, [])
        self.assertEqual(result["used_tools"], ["search_song_text"])
        self.assertEqual(catalog.run_tool.call_args.args[-1], {"song":"Drowning"})
        self.assertEqual(model.select_song_tools.call_args.args[1], [])
        self.assertNotIn("이전 비교", str(model.select_song_tools.call_args.args[0]))
