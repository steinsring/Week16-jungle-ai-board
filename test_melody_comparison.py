import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from database import Database
from mcp_server import respond
from score_analysis import analyze_model
from score_vectors import encode_bars, store_model
from song_agent import SongAgent
from song_catalog import SongCatalog
from song_tools import SIMILAR_SEARCHES, SongTools


TOOL = "search_similar_vocal_melodies"
QUESTION = "코드 진행 말고 보컬의 멜로디 라인이 비슷한걸 말한거임."


def install(db, key, title, steps, *, first=1, tempo=120, delay=0, voice=False):
    with db.connection() as conn:
        conn.execute("INSERT INTO songs VALUES (?, ?, '밴드', '', '', '[]', '', '', '')", (key, title))
    bars = []
    for i, bar in enumerate(steps):
        events = [{"type": "note", "pitch": {"step": note, "octave": 4},
                   "offset": j * 4 + delay, "duration": 4 - delay,
                   "voice": j % 2 + 1 if voice else 1} for j, note in enumerate(bar)]
        bars.append({"number": first + i, "events": events})
    model = {"defaults": {"divisions": 4, "tempo": tempo}, "parts": [{"id": "lead", "measures": bars}]}
    ref = {"song_id": key, "score_id": "edition", "model_id": "id", "model_sha": "sha", "title": "악보",
           "parts": [{"id": "lead", "name": "보컬", "instrument": "vocals"}]}
    store_model(db, ref, encode_bars(model, ref), analyze_model(model, ref))


class MelodyComparisonTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "melody.sqlite3")
        self.models = Mock(mode="raon")
        self.catalog = SongCatalog(self.db)
        self.tools = SongTools(self.catalog, self.models)
        # The original itself repeats exactly. An octave-free pitch-class
        # comparison would also miss the exact transposition into F major.
        install(self.db, "original", "기준곡", ["CDED"] * 8, first=10)
        install(self.db, "different", "비교곡", ["", "FGAG", "FGAG", "FGAG", "FGAG"], first=30, tempo=76)
        install(self.db, "delayed", "다른리듬", ["FGAG"] * 4, delay=1)
        install(self.db, "opposite", "반대방향", ["EDCD"] * 4)
        install(self.db, "flat", "한음", ["CCCC"] * 4)
        install(self.db, "duet", "다른성부", ["CDED"] * 4, voice=True)

    def search(self, **kwargs):
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": TOOL, "arguments": {"song": "original", **kwargs}}}
        return respond(request, self.tools)["result"]

    def test_rank_ignores_key_and_tempo_but_checks_motion_timing_and_voice(self):
        result = self.search(start_bar=14)["structuredContent"]
        self.assertEqual([s["id"] for s in result["song_scores"]], ["different", "delayed"])
        self.assertEqual(result["comparison"]["kind"], "melody")
        self.assertEqual(result["evidence"][0]["data"]["유사도"], 1)
        a, b = result["comparison"]["pairs"][0]
        self.assertEqual((a["range"], b["range"]), ("14–17마디", "31–34마디"))
        self.assertEqual((a["bpm"], b["bpm"]), (120, 76))
        self.assertEqual(a["motif"]["intervals"][:3], [2, 2, -2])
        self.assertEqual(b["motif"]["notes"][:4], ["F4", "G4", "A4", "G4"])
        self.assertEqual(result["sources"], [b, a])
        for side, start in [(a, 4), (b, 1)]:
            self.assertEqual(side["clip"]["preferred_part"], "lead")
            span, = side["clip"]["spans"]
            self.assertEqual((span["start"]["bar"], span["end"]["bar"], span["end"]["q"]), (start, start+3, 4))

    def test_missing_evidence_never_falls_back_to_the_same_song(self):
        for args in [{"song": "flat"}, {"start_bar": 15}, {"start_bar": 999}]:
            result = self.search(**args)["structuredContent"]
            self.assertTrue(result["insufficient"])
            self.assertFalse(result["sources"])
        for value in (0, 9, True):
            self.assertTrue(self.search(length=value)["isError"])
        with self.db.connection() as conn:
            conn.execute("UPDATE score_bars SET meter_beats=3 WHERE song_id!='original'")
        result = self.search()["structuredContent"]
        self.assertTrue(result["insufficient"])
        self.assertNotIn("comparison", result)

    def test_agent_replans_a_self_match_and_only_selects_requested_facts(self):
        history = [{"question": "다른 노래 중에서 비슷한 진행이 있나?", "answer": "이전 답변",
                    "songs": ["different"], "listening": {"song": "different", "pair": ["original", "different"]}}]
        self.models.generate.return_value = "REDO"
        def call(name, **args):
            return {"tool_calls": [{"id": name, "function": {
                "name": name, "arguments": json.dumps({"plan": [name], **args})}}]}

        self.models.select_song_tools.side_effect = [
            call("search_score_patterns", song="original", part="vocals"),
            call(TOOL),
            {"content": json.dumps({"include": {"notes": "음이름도", "score": "점수도"},
                                    "answer": "잘못된 제목 777마디 [1]"})},
        ]
        result = SongAgent(self.catalog, self.models).run(QUESTION + " 음이름도 보여줘.", history=history)
        self.assertEqual(result["steps"][0]["error"]["code"], "comparison_scope")
        self.assertEqual(result["used_tools"], [TOOL])
        self.assertEqual(result["answer_origin"], "comparison")
        self.assertNotIn("777", result["answer"])
        self.assertIn("F4 → G4", result["answer"])
        self.assertNotIn("유사도", result["answer"])
        self.assertFalse(result["steps"][0]["cited"])
        self.assertTrue(result["steps"][1]["cited"])

    def test_scope_and_tool_selection_are_distinct_from_citation_order_and_player(self):
        context = {"question": "이거랑 비슷한 진행을 가진 다른 곡이 있나?",
                   "answer": "지난 추천 설명", "songs": ["different", "delayed"],
                   "comparison": {"kind": "chords", "pair": ["original", "different"]}}

        def select(messages, tools, *, required):
            if required:
                offered = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
                self.assertEqual(set(offered), SIMILAR_SEARCHES)
                self.assertNotIn("song", offered[TOOL]["properties"])
                # Even a stray argument must not substitute the currently shown B.
                return {"tool_calls": [{"id": "q", "function": {"name": TOOL, "arguments":
                    json.dumps({"plan": [TOOL], "song": "flat", "artist": "없음"})}}]}
            self.assertNotIn("지난 추천 설명", str(messages))
            self.assertFalse(tools)
            facts = json.loads(messages[-1]["content"])["근거"]
            return {"content": " ".join(f'{item["title"]} {item["citation"]}' for item in facts)}

        self.models.select_song_tools.side_effect = select
        for scope, question, playing, expected in (
                ("REDO", QUESTION, "different", "original"),
                ("REDO", "화성은 빼고 노래 선율로 다시 골라 줘", None, "original"),
                ("PLAYING", "지금 듣는 곡이랑 선율이 비슷한 노래", "different", "different"),
                ("RECOMMENDED", "추천해준 곡 기준으로 찾아줘", "original", "different")):
            history = [dict(context)]
            if playing:
                history[0]["listening"] = {"song": playing, "pair": ["original", "different"], "bar": 31}
            self.models.generate.return_value = scope
            result = SongAgent(self.catalog, self.models).run(question, history=history)
            self.assertEqual(result["used_tools"], [TOOL])
            self.assertEqual(result["steps"][0]["comparison_scope"], scope)
            self.assertEqual(result["steps"][0]["query"], {"song": expected})
            a, b = result["comparison"]["pairs"][0]
            self.assertEqual(a["id"], expected)
            self.assertNotEqual(a["id"], b["id"])
            self.assertEqual([s["id"] for s in result["sources"]], [b["id"], a["id"]])
            self.assertTrue(result["steps"][0]["cited"])


if __name__ == "__main__":
    unittest.main()
