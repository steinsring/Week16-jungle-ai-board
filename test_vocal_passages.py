import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from database import Database
from score_analysis import analyze_model
from score_vectors import encode_bars, store_model
from vocal_passages import FOCUSES, leap_size, vocal_candidates


def tone(offset, length, step="C", octave=4, **kwargs):
    return {"type": "note", "offset": offset, "duration": length,
            "pitch": {"step": step, "octave": octave}, **kwargs}


class VocalPassageTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "test.sqlite3")
        self.song = {"id": "s", "title": "테스트곡", "artist": "밴드"}
        with self.db.connection() as conn:
            conn.execute("INSERT INTO songs VALUES ('s', '테스트곡', '밴드', '', '', '[]', '', '', '')")

    def install(self, *bars, octave_shift=0, tempo=120):
        model = {"defaults": {"divisions": 4, "tempo": tempo},
                 "parts": [{"id": "v", "measures": [{"number": i + 11, "events": events}
                                                     for i, events in enumerate(bars)]}]}
        ref = {"song_id": "s", "score_id": "score", "title": "보컬 판본", "model_sha": "sha", "model_id": "m",
               "parts": [{"id": "v", "instrument": "vocals", "name": "보컬",
                          "transpose": {"octaveChange": octave_shift}}]}
        store_model(self.db, ref, encode_bars(model, ref), analyze_model(model, ref))

    def get(self, focus=None):
        return vocal_candidates(self.db, self.song, "score", "v", focus)

    def test_discovery_detail_and_repeat_count_use_same_edition(self):
        low = [tone(0, 16)]
        high = [tone(0, 4, "A"), tone(4, 4, "B"), tone(8, 4, "C", 5), tone(12, 4, isRest=True)]
        self.install(low, low, low, high, high, octave_shift=-1)
        found = self.get()
        self.assertEqual([c["focus"] for c in found["candidates"]], [[key] for key in FOCUSES])
        self.assertEqual(found["part_scope"], {"part": "vocals", "part_id": "v", "score_id": "score",
                                               "song": "s", "edition": "보컬 판본"})
        detail = self.get("tessitura")
        self.assertEqual(detail["part_scope"], found["part_scope"])
        self.assertEqual(len(detail["sources"]), 1)
        source = detail["sources"][0]
        self.assertEqual(source["clip"], found["sources"][0]["clip"])
        self.assertEqual(source["clip"]["spans"][0]["start"]["bar"], 3)
        self.assertEqual(source["vocal_pattern"], {"edition": "보컬 판본", "duration": 1.5,
                                                   "notes": [[0, .5, 57], [.5, .5, 59], [1, .5, 60]]})
        facts = detail["evidence"][0]["data"]
        self.assertIn("A3", facts["곡 내 높은 음역 기준"])
        self.assertEqual(facts["같은 구절 시작 위치 일부"], ["14마디 1박", "15마디 1박"])
        self.assertEqual(facts["음정과 음 길이가 같은 구절 수(본 구간 포함)"], 2)
        self.assertEqual(facts["다음 음까지 악보상 공백(초)"], .5)
        self.assertEqual(facts["이 구간을 포함한 연속 구절 시작"], "11마디 1박")
        self.assertEqual(facts["해당 구절 전체의 쉼표 없는 시간(초)"], 7.5)
        self.assertEqual(facts["악보 전체 최고음"], "C4 · 14마디 3박 · 0.5초")
        self.assertEqual(facts["악보 전체 최저음"], "C3 · 11마디 1박")
        self.assertEqual(self.get("leap")["evidence"][0]["data"]["이동 반음 수"], 9)

    def test_range_is_distinct_from_the_selected_segment(self):
        self.install([tone(0, 4, "A", 3), tone(4, 4, "G", 4), tone(8, 4, "E", 4)], octave_shift=-1)
        peak = self.get("peak")
        facts = peak["evidence"][0]["data"]
        self.assertEqual(facts["구간 음역"], ["G3", "G3"])
        self.assertEqual(facts["해당 보컬 악보 전체 음역"], "A2–G3 (10반음)")
        self.assertIn("A2–G3 (10반음)", peak["answer"])
        for row in self.get()["candidates"]:
            self.assertEqual(row["해당 보컬 악보 전체 음역"], "A2–G3 (10반음)")

    def test_tied_high_note_across_tempo_change_is_one_onset(self):
        self.install([tone(0, 12), tone(12, 4, "A", tie={"start": True})],
                     [{"type": "direction", "offset": 0, "sound": {"tempo": 60}},
                      tone(0, 4, "A", tie={"stop": True}), tone(4, 4, "B")])
        sustain = self.get("sustain")
        span = sustain["sources"][0]["clip"]["spans"][0]
        self.assertEqual((span["start"]["bar"], span["end"]["bar"], span["end"]["q"]), (0, 1, 1))
        self.assertEqual(sustain["sources"][0]["vocal_pattern"]["notes"], [[0, 1.5, 69]])
        self.assertEqual(sustain["evidence"][0]["data"]["곡 전체에서 같은 높이의 음 시작 횟수"], 1)
        self.assertEqual(self.get("tessitura")["sources"][0]["vocal_pattern"]["notes"],
                         [[0, 1.5, 69], [1.5, 1, 71]])

    def test_sustain_counts_the_same_length_and_separates_prior_gap_from_phrase_gap(self):
        self.install([tone(0, 4), tone(4, 4, isRest=True), tone(8, 4), tone(12, 4, "A")],
                     [tone(0, 8, "A"), tone(8, 8, isRest=True)],
                     [tone(0, 4, "A")])
        result = self.get("sustain")["evidence"][0]
        self.assertEqual(result["data"]["곡 전체에서 같은 높이의 음 시작 횟수"], 3)
        facts = result["agent_facts"]
        self.assertNotIn("곡 전체에서 같은 높이의 음 시작 횟수", facts)
        self.assertEqual(facts["같은 성부에서 높이와 길이가 같은 단음 수(본 음 포함)"], 1)
        self.assertEqual(facts["해당 단음 시작 위치 일부"], ["12마디 1박"])
        self.assertEqual(facts["구간 직전 악보상 공백(초)"], 0)
        self.assertEqual(facts["이 구간을 포함한 연속 구절 시작"], "11마디 3박")
        self.assertEqual(facts["구간 진입 전 쉼표 없이 이어진 시간(초)"], 1)
        self.assertEqual(facts["연속 구절 직전 악보상 공백(초)"], .5)
        self.assertEqual(facts["다음 음까지 악보상 공백(초)"], 1)

    def test_phrase_measures_only_bounded_gaps_in_the_same_voice(self):
        self.install([tone(0, 4), tone(4, 12, "G", voice=2), tone(8, 4, "A"), tone(12, 4, "B")],
                     [{"type": "direction", "offset": 0, "sound": {"tempo": 60}}, tone(4, 4, "D")])
        facts = self.get("phrase")["evidence"][0]["data"]
        self.assertEqual(facts["구간 직전 악보상 공백(초)"], .5)
        self.assertEqual(facts["다음 음까지 악보상 공백(초)"], 1)
        self.assertNotIn("구간 직전 악보상 공백(초)", self.get("low")["evidence"][0]["data"])

    def test_leap_direction_and_octave_split_are_measured(self):
        self.install([tone(0, 4, "D", 5), tone(4, 4, "C", 4)])
        facts = self.get("leap")["evidence"][0]["data"]
        self.assertEqual(facts["이동 반음 수"], 14)
        self.assertEqual(facts["도약 방향과 크기"], "하행 1옥타브 + 2반음")
        self.assertEqual(leap_size(14), "상행 1옥타브 + 2반음")
        self.assertEqual(leap_size(12), "상행 1옥타브")
        self.assertEqual(leap_size(-7), "하행 7반음")

    def test_rest_chord_and_different_voices_do_not_create_fake_leaps(self):
        self.install([tone(0, 4), tone(4, 4, "D"), tone(8, 4, "G", 5), tone(8, 4, "A", 5),
                      tone(12, 4), tone(12, 4, "B", 5, voice=2)],
                     [tone(0, 4, isRest=True), tone(4, 4, "A", 5), tone(8, 4, "C", 6, isCue=True),
                      tone(12, 4, "C", 6, isGrace=True)])
        self.assertEqual(self.get("leap")["evidence"][0]["data"]["도약"], "C4 → D4")
        self.assertEqual(self.get("phrase")["sources"][0]["vocal_pattern"]["duration"], 1)
        self.assertEqual(self.get("peak")["evidence"][0]["data"]["구간 음역"], ["B5", "B5"])

    def test_no_unrelated_fallback_when_focus_or_part_is_missing(self):
        self.install([tone(0, 4), tone(8, 4)])
        self.assertIsNone(self.get("leap"))
        self.assertIsNone(self.get("tessitura"))
        self.assertIsNone(self.get("unknown"))
        self.assertIsNone(vocal_candidates(self.db, self.song, "other", "v"))
        self.assertIsNone(vocal_candidates(self.db, self.song, "score", "other"))

    def test_overlapping_attacks_are_not_a_single_melody(self):
        self.install([tone(0, 16), tone(4, 4, "D"), tone(8, 4, "A")])
        self.assertIsNone(self.get("leap"))
        self.assertIsNone(self.get("phrase"))

    def test_timing_is_unavailable_without_tempo(self):
        self.install([tone(0, 4)], tempo=0)
        self.assertIsNone(self.get())


if __name__ == "__main__":
    unittest.main()
