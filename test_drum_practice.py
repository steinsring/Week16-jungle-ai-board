import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from database import Database
from drum_passages import Onset, coordination, practice_load, regular_roll, time_windows
from score_analysis import analyze_model
from score_vectors import encode_bars, store_model
from song_catalog import SongCatalog
from song_tools import SongTools


def hits(times, voice="스네어"):
    return [Onset(t, {}, {}, [voice]) for t in times]


class DrumPracticeTests(unittest.TestCase):
    def test_same_total_hits_reward_independent_onsets_and_coordination(self):
        # 16 attacks either as eight unisons or a continuous alternating line.
        paired = hits([i / 2 for i in range(8)])
        linear = hits([i / 4 for i in range(16)])
        for event in paired:
            event.voices.append("킥")
        for event in linear[1::2]:
            event.voices = ["킥"]
        self.assertEqual(coordination(paired), (0, 8))
        self.assertEqual(coordination(linear), (15, 0))
        self.assertGreater(practice_load(linear, 4), practice_load(paired, 2))
        self.assertGreater(practice_load(linear, 4), practice_load(hits([i / 4 for i in range(16)]), 4))
        # Adding more voices to an already simultaneous hit does not increase its weight.
        score = practice_load(paired, 2)
        for event in paired:
            event.voices.append("크래시")
        self.assertEqual(practice_load(paired, 2), score)

    def test_peak_and_sustained_practice_choose_distinct_passages(self):
        peak = hits([i / 10 for i in range(9)])
        for event in peak:
            event.voices.append("크래시")
        sustained = hits([6 + i / 6 for i in range(24)])
        result = time_windows(peak + sustained, 10)
        self.assertEqual(result["hits"], (0, 9, 1))
        self.assertEqual(result["difficulty"], (9, 33, 4))
        self.assertNotIn("difficulty", time_windows(peak, 3))

    def test_a_simultaneous_kick_preserves_the_snare_roll_but_an_intervening_kick_breaks_it(self):
        events = hits([0, .125, .25, .375, .5])
        events[2].voices.append("킥")
        self.assertEqual(regular_roll(events), (0, 5, "스네어"))
        events[2].voices = ["킥"]
        self.assertIsNone(regular_roll(events))

    def test_irregular_spacing_and_unidentified_drums_do_not_create_a_run(self):
        self.assertIsNone(regular_roll(hits([0, .1, .25, .5, 1])))
        self.assertIsNone(regular_roll(hits([0, .1, .2], "미확인 타악기")))
        self.assertIsNone(regular_roll(hits([0, 2, 4])))
        self.assertEqual(regular_roll(hits([0, .1, .2, .25, .3, .35])), (2, 6, "스네어"))

    def test_one_second_density_does_not_count_the_right_boundary(self):
        # Five notes include the endpoint at 1s. Both runs have four attacks
        # per half-open second, so the longer six-hit run wins the tie.
        events = hits([0, .25, .5, .75, 1]) + hits([2, 2.29, 2.58, 2.87, 3.16, 3.45], "킥")
        self.assertEqual(regular_roll(events), (5, 11, "킥"))

    def test_discovery_and_mcp_return_whole_run_across_bars_with_matching_chart(self):
        folder = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        db = Database(Path(folder.name) / "practice.sqlite3")
        with db.connection() as conn:
            conn.execute("INSERT INTO songs VALUES ('track', '연습', '밴드', '', '', '[]', '', '', '')")

        def measure(label, offsets):
            events = [{"type": "note", "offset": at, "duration": 1, "midiUnpitched": channel}
                      for at, channel in offsets]
            return {"number": label, "events": events}

        bars = [measure(7, [(i, 38) for i in range(12, 16)] + [(14, 36)]),
                measure(8, [(i, 38) for i in range(6)] + [(2, 36)])]
        model = {"defaults": {"divisions": 4, "tempo": 120}, "parts": [{"id": "d", "measures": bars}]}
        ref = {"song_id": "track", "score_id": "edition", "model_sha": "sha", "model_id": "m",
               "title": "테스트 악보", "parts": [{"id": "d", "instrument": "drums", "name": "드럼"}]}
        store_model(db, ref, encode_bars(model, ref), analyze_model(model, ref))
        tools = SongTools(SongCatalog(db), None)
        result = tools.call("search_score_difficulty", {"song": "track", "part": "drums"}, origin="mcp")["data"]
        candidate, = [c for c in result["candidates"] if "roll" in c["focus"]]
        scope = {k: result["part_scope"][k] for k in ("song", "part_id", "score_id")}
        detail = tools.call("get_drum_passage", {**scope, "focus": "roll"}, origin="mcp")["data"]
        source, = detail["sources"]
        facts = detail["evidence"][0]["agent_facts"]
        key = "구간 내 같은 악기 등간격 연타"
        self.assertEqual(candidate[key], facts[key])
        self.assertEqual(facts[key], {"악기": "스네어", "연속 타수": 10, "타격 간격(ms)": 125,
                                      "첫 타격": "7마디 4박", "마지막 타격": "8마디 2.25박",
                                      "함께 친 악기별 횟수": {"킥": 2}})
        self.assertEqual(facts["동시타 포함 타수"], 12)
        self.assertIn("킥 동시타는 연타 중 3·7번째", detail["answer"])
        self.assertEqual(detail["evidence"][0]["examples"], [detail["answer"].removesuffix(" [1]")])
        self.assertEqual(len(source["drum_pattern"]["onsets"]), 10)
        span, = source["clip"]["spans"]
        self.assertEqual((span["start"]["bar"], span["end"]["bar"]), (0, 1))
        self.assertGreater(source["drum_pattern"]["duration"], source["drum_pattern"]["onsets"][-1][0])
