import os
import sqlite3
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from database import SCHEMA
from score_analysis import analyze_model, note_position
from score_solos import _solo_marks, find_score_solo
from score_vectors import encode_bars, store_model


SONG = {"id": "track", "title": "곡", "artist": "밴드"}
REST = [{"type": "note", "duration": 16, "isRest": True}]
HELD = [{"type": "note", "duration": 16, "tie": {"stop": True}}]
NOTES = [{"type": "note", "offset": i, "duration": 1} for i in range(16)]


def mark(name, offset=0, kind="words"):
    return {"type": "direction", "offset": offset, "directionTypes": [{"type": kind, "value": name}]}


def staff(name, instrument, *bars):
    return {"id": name, "name": name, "instrument": instrument, "measures": [{"events": events} for events in bars]}


class ScoreSoloTests(unittest.TestCase):
    def setUp(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.row_factory = sqlite3.Row
        connection.executescript(SCHEMA)
        self.database = SimpleNamespace(connection=lambda: connection)
        self.models = {}
        _solo_marks.cache_clear()
        self.addCleanup(_solo_marks.cache_clear)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"SONG_SOURCE_BASE_URL": "https://example.org"}))
        self.fetch = stack.enter_context(patch("score_solos._read_score_model",
                                               side_effect=lambda base, song, score, sha: self.models[score]))

    def index(self, score_id, *parts, tempo=None):
        model = {"defaults": {"divisions": 4, "tempo": tempo}, "parts": list(parts)}
        self.models[score_id] = model
        ref = {"song_id": SONG["id"], "score_id": score_id, "model_id": score_id, "model_sha": score_id,
               "title": score_id, "parts": []}
        store_model(self.database, ref, encode_bars(model, ref), analyze_model(model, ref))

    def add_passage(self, text, source="description"):
        with self.database.connection() as db:
            db.execute("""INSERT INTO song_chunks(song_id,source,language,position,text,model,embedding)
                          VALUES ('track',?,'ko',1,?,'mock',zeroblob(1536))""", (source, text))

    def test_solo_with_sparse_backing_requires_both_text_and_repeated_score_evidence(self):
        chord = [{"type": "note", "offset": 8, "duration": 8, "pitch": {"step": s, "octave": 4}}
                 for s in "CEG"]
        self.index("a", staff("Drums", "drums", NOTES, NOTES, NOTES, NOTES),
                   staff("Bass", "bass", NOTES, HELD, NOTES, HELD),
                   staff("Piano", "piano", NOTES, chord, NOTES, chord))
        self.add_passage("드럼 솔로를 들었지.", source="lyrics")
        self.assertTrue(find_score_solo(self.database, SONG, "drums")["insufficient"])
        self.add_passage("여기서 드럼 솔로가 나옵니다.")
        result = find_score_solo(self.database, SONG, "drums")
        fact = result["evidence"][0]["data"]
        self.assertEqual(fact["basis"], "accompanied_candidate")
        self.assertEqual(fact["추천 시작 후보"], "2마디")
        self.assertIn("2·4마디", result["answer"])
        self.assertNotIn("단독", result["answer"])
        self.assertEqual(result["sources"][0]["section"], "description")
        self.assertEqual(result["sources"][0]["clip"]["spans"][0], {
            "start": note_position("Drums", 1, 0), "end": note_position("Drums", 1, 4)})

    def test_equally_long_solo_candidates_retain_both_written_phrases(self):
        self.index("a", staff("Drums", "drums", NOTES[::2], NOTES, NOTES[::2], REST, REST, NOTES, NOTES, NOTES),
                   staff("Bass", "bass", NOTES[:1], NOTES, NOTES[:1], REST, REST, NOTES[:1], NOTES, NOTES[:1]), tempo=120)
        self.add_passage("중간에 드럼 솔로가 나와요.")
        for focus in ("location", "difficulty"):
            result = find_score_solo(self.database, SONG, "drums", focus=focus)
            self.assertEqual(result["sources"][0]["practice_bars"], ["1", "3", "6", "8"])
            self.assertEqual(result["sources"][0]["clip"]["spans"][0]["start"]["bar"], 5)

    def test_one_exposed_bar_does_not_locate_a_documented_solo(self):
        self.index("a", staff("Drums", "drums", NOTES, NOTES), staff("Bass", "bass", NOTES, [NOTES[0]]))
        self.add_passage("드럼 솔로가 유명합니다.")
        result = find_score_solo(self.database, SONG, "drums")
        self.assertFalse(result["sources"][0]["playable"])
        self.assertNotIn("clip", result["sources"][0])
        difficulty = find_score_solo(self.database, SONG, "drums", focus="difficulty")
        self.assertIn("난이도를 비교하기 어려워요", difficulty["answer"])
        self.assertNotIn("clip", difficulty["sources"][0])

    def test_difficulty_measures_only_documented_foreground_bars(self):
        run = [{**note, "midiUnpitched": 38 if i < 4 else 45} for i, note in enumerate(NOTES)]
        run.append({**NOTES[0], "midiUnpitched": 36})
        self.index("a", staff("Drums", "drums", NOTES[::2], run, NOTES[::2], run, REST),
                   staff("Bass", "bass", NOTES, [NOTES[0]], NOTES, [NOTES[0]], REST), tempo=120)
        self.add_passage("드럼 솔로가 나옵니다.")
        location = find_score_solo(self.database, SONG, "drums")
        result = find_score_solo(self.database, SONG, "drums", focus="difficulty")
        self.assertNotIn("difficulty", location["evidence"][0]["data"])
        self.assertEqual(location["sources"][0]["clip"], result["sources"][0]["clip"])
        self.assertIn("2·4마디", result["sources"][0]["label"])
        self.assertEqual(len(result["sources"][0]["drum_pattern"]["onsets"]), 16)
        data = result["evidence"][0]["data"]["difficulty"]
        self.assertEqual([b["bar"] for b in data["bars"]], ["2", "4"])
        self.assertEqual(data["comparison"], {"other_active_bars": 2, "median_onsets_per_second": 8,
                                              "other_median_onsets_per_second": 4, "ratio": 2})
        first = data["bars"][0]
        self.assertEqual((first["hits"], first["onsets"], first["simultaneous_onsets"]), (17, 16, 1))
        self.assertEqual(first["kit_changes"], 2)
        self.assertEqual(first["regular_run"]["interval_ms"], 125)
        self.assertEqual(first["regular_run"]["onsets"], 16)
        self.assertIn("2배", result["answer"])

    def test_mark_mid_bar_and_tempo_change_ignore_earlier_attacks(self):
        change = {"type": "direction", "offset": 8, "sound": {"tempo": 120}}
        self.index("a", staff("Drums", "drums", NOTES, NOTES + [change, mark("Dr. Solo", 8)]),
                   staff("Bass", "bass", NOTES, NOTES), tempo=60)
        result = find_score_solo(self.database, SONG, "drums", focus="difficulty")
        data = result["evidence"][0]["data"]["difficulty"]
        self.assertEqual(result["sources"][0]["clip"]["spans"][0]["start"]["q"], 2)
        self.assertEqual(data["quarter_bpm"], [120])
        self.assertEqual(data["bars"][0]["seconds"], 1)
        self.assertEqual(data["bars"][0]["onsets"], 8)
        self.assertEqual(data["bars"][0]["regular_run"]["beat"], 3)
        self.assertEqual(data["comparison"]["ratio"], 2)
        self.assertIn("3박부터 마디 끝까지", result["answer"])

    def test_isolated_guitar_uses_onsets_and_not_drum_hits(self):
        self.index("a", staff("Guitar", "guitar", NOTES, NOTES[::2], NOTES[::2]),
                   staff("Bass", "bass", NOTES, REST, REST), tempo=120)
        result = find_score_solo(self.database, SONG, "guitar", focus="difficulty")
        data = result["evidence"][0]["data"]["difficulty"]
        self.assertEqual(data["comparison"]["ratio"], 0.5)
        self.assertEqual(data["scope"], "2–3마디")
        self.assertNotIn("hits", data["bars"][0])
        self.assertNotIn("drum_pattern", result["sources"][0])

    def test_unavailable_tempo_or_missing_comparison_does_not_create_a_rating(self):
        self.index("a", staff("Drums", "drums", NOTES + [mark("Drum Solo")]))
        self.index("b", staff("Drums", "drums", NOTES + [mark("Drum Solo")]), tempo=120)
        for edition, reason in [("a", "템포"), ("b", "비교할 다른 연주 마디")]:
            result = find_score_solo(self.database, SONG, "drums", score_id=edition, focus="difficulty")
            data = result["evidence"][0]["data"]["difficulty"]
            self.assertIn(reason, result["answer"])
            self.assertNotIn("ratio", data.get("comparison", {}))

    def test_negative_or_wrong_instrument_description_is_not_solo_evidence(self):
        self.index("a", staff("Drums", "drums", NOTES, NOTES), staff("Bass", "bass", [NOTES[0]], [NOTES[0]]))
        self.add_passage("기타 솔로가 있어요. 드럼 솔로는 없어요.")
        self.assertTrue(find_score_solo(self.database, SONG, "drums")["insufficient"])

    def test_named_solo_with_accompaniment_beats_isolation_on_another_edition(self):
        self.index("a", staff("Drums", "drums", NOTES, NOTES), staff("Bass", "bass", NOTES, REST))
        self.index("b", staff("Drums", "drums", NOTES, NOTES),
                   staff("Bass", "bass", NOTES, NOTES + [mark("[Drum Solo]", 6)]))
        result = find_score_solo(self.database, SONG, "drums")
        self.assertEqual(result["evidence"][0]["data"]["basis"], "explicit")
        self.assertIn("2마디 2.5박", result["answer"])
        self.assertEqual(result["sources"][0]["clip"],
                         {"score_id": "b", "preferred_part": "Drums",
                          "spans": [{"start": note_position("Drums", 1, 1.5)}]})
        selected = find_score_solo(self.database, SONG, "drums", score_id="a")
        self.assertIn("단독 연주 후보", selected["answer"])
        self.assertEqual(selected["sources"][0]["clip"]["score_id"], "a")

    def test_generic_or_other_instrument_mark_and_dense_playing_are_not_proof(self):
        self.index("a", staff("Drums", "drums", NOTES + [mark("Solo")], NOTES + [mark("기타 솔로")]),
                   staff("Guitar", "guitar", NOTES, NOTES))
        result = find_score_solo(self.database, SONG, "drums")
        self.assertTrue(result["insufficient"])
        self.assertIn("반주", result["answer"])
        for key in ("song_scores", "sources", "evidence"):
            self.assertFalse(result[key])
        self.assertIn("기타 솔로", find_score_solo(self.database, SONG, "guitar")["answer"])

    def test_full_rests_only_and_continuous_clip(self):
        self.index("a", staff("Drums", "drums", NOTES, NOTES, NOTES, NOTES, NOTES, NOTES),
                   staff("Bass", "bass", NOTES, HELD, REST, REST, [], REST),
                   staff("Piano", "piano", NOTES, REST, REST, REST, REST, HELD))
        result = find_score_solo(self.database, SONG, "drums")
        self.assertIn("단독 연주 후보", result["answer"])
        self.assertEqual(result["evidence"][0]["range"], "3–4마디")
        self.assertEqual(result["evidence"][0]["data"]["resting_parts"], ["Bass", "Piano"])
        self.assertEqual(result["evidence"][0]["data"]["resting_part_count"], 2)
        self.assertEqual(result["evidence"][0]["data"]["compared_part_count"], 3)
        self.assertEqual(result["sources"][0]["clip"]["spans"], [{"start": note_position("Drums", 2, 0)}])

    def test_solo_in_another_staff_of_same_instrument(self):
        self.index("a", staff("Guitar 1", "guitar", NOTES + [mark("Guitar 2 Solo", kind="rehearsal")]),
                   staff("Guitar 2", "guitar", NOTES))
        result = find_score_solo(self.database, SONG, "guitar")
        self.assertEqual(result["evidence"][0]["part"], "Guitar 2")
        self.assertTrue(find_score_solo(self.database, SONG, "guitar", part_id="Guitar 1")["insufficient"])

    def test_missing_or_single_staff_and_silent_target_never_imply_isolation(self):
        self.index("a", staff("Drums", "drums", NOTES))
        self.index("b", staff("Drums", "drums", REST), staff("Bass", "bass", NOTES + [mark("Drum Solo")]))
        self.index("c", staff("Drums", "drums", NOTES, NOTES), staff("Bass", "bass", NOTES))
        self.index("d", staff("Drums", "drums", NOTES, [NOTES[0]] * 3), staff("Bass", "bass", NOTES, REST))
        for score in ("a", "b", "c", "d", "missing"):
            with self.subTest(score=score):
                result = find_score_solo(self.database, SONG, "drums", score_id=score)
                self.assertTrue(result["insufficient"])
                self.assertFalse(result["sources"])

    def test_offline_does_not_claim_omitted_marks(self):
        self.index("a", staff("Drums", "drums", NOTES), staff("Bass", "bass", NOTES))
        self.fetch.side_effect = OSError("offline")
        result = find_score_solo(self.database, SONG, "drums")
        self.assertTrue(result["insufficient"])
        self.assertIn("읽지 못해", result["answer"])

    def test_sparse_backing_requires_foreground_contrast_without_liner_notes(self):
        chord = [{"type":"note","offset":8,"duration":8,"pitch":{"step":s,"octave":4}} for s in "CEG"]
        self.index("a", staff("Drums","drums", NOTES[::4], NOTES, NOTES[::4], NOTES),
                   staff("Bass","bass", NOTES, HELD, NOTES, HELD),
                   staff("Keys","piano", NOTES, chord, NOTES, chord), tempo=120)
        result = find_score_solo(self.database, SONG, "drums")
        self.assertIn("2·4마디",result["answer"])
        self.assertIn("솔로 후보", result["answer"])
        self.assertNotIn("곡 설명",result["evidence"][0]["data"])
        self.assertNotIn("단독",result["answer"])
        self.assertEqual(result["sources"][0]["clip"]["preferred_part"],"Drums")
        difficulty = find_score_solo(self.database, SONG, "drums", focus="difficulty")
        self.assertEqual(result["sources"][0]["clip"],difficulty["sources"][0]["clip"])

    def test_sustained_backing_and_missing_staves_are_distinct(self):
        for edition, backing in [("a", HELD), ("b", [])]:
            self.index(edition, staff("Drums","drums", NOTES[::4], NOTES, NOTES[::4], NOTES),
                       staff("Keys","piano", NOTES, backing, NOTES, backing))
        result = find_score_solo(self.database, SONG, "drums",score_id="a")
        self.assertIn("솔로 후보",result["answer"])
        self.assertTrue(find_score_solo(self.database, SONG, "drums",score_id="b")["insufficient"])
