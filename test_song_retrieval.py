import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from database import Database
from drum_passages import Onset, moving_floor, pattern_windows, time_windows, timed_onsets
from mcp_server import respond
from score_analysis import analyze_model
from score_retrieval import note_data
from score_vectors import encode_bars, store_model
from score_video import load_score_clip
from song_agent import SongAgent
from song_catalog import SongCatalog
from song_evidence import EvidenceBook
from song_tools import SongTools


def install(db, song, title, labels):
    with db.connection() as conn:
        conn.execute("INSERT INTO songs VALUES (?, ?, '밴드', '', '', '[]', '', '', '')", (song, title))
    measures = []
    for i, label in enumerate(labels):
        # One simultaneous hit, an offbeat and a sub-slot snare; omit the third bar.
        points = [] if i == 2 else [(0, 36), (0, 42), (4, 36), (25 if i % 2 == 0 else 26, 38)]
        events = [{"type": "note", "offset": at, "duration": 1, "midiUnpitched": channel}
                  for at, channel in points]
        measures.append({"number": label, "events": events})
    model = {"defaults": {"divisions": 8, "tempo": 120}, "parts": [{"id": "d", "measures": measures}]}
    reference = {"song_id": song, "score_id": "edition", "model_sha": "sha", "model_id": "model", "title": title,
                 "parts": [{"id": "d", "instrument": "drums", "name": "드럼"}]}
    store_model(db, reference, encode_bars(model, reference), analyze_model(model, reference))


def call(i, tool_name, **args):
    return {"tool_calls": [{"id": str(i), "function": {"name": tool_name, "arguments": json.dumps(args)}}]}


class ScoreRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(self.folder.cleanup)
        env = patch.dict(os.environ, {"SONG_SOURCE_BASE_URL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.db = Database(Path(self.folder.name) / "test.sqlite3")
        self.models = Mock(mode="raon")
        self.models.generate.return_value = "PART"
        self.catalog = SongCatalog(self.db)
        self.tools = SongTools(self.catalog, self.models)
        install(self.db, "track", "테스트곡", [7, 8, 9, 10, 11, 12])
        install(self.db, "other", "다른곡", [31, 32])

    def retrieve(self, name, **args):
        result = self.tools.call(name, {"song": "테스트곡", "part": "drums", **args}, origin="mcp")
        self.assertTrue(result["ok"], result)
        return result["data"]

    def test_read_unquantized_positions_and_keep_simultaneous_hits(self):
        result = self.retrieve("get_score_bars", start_bar=7)
        bar = result["evidence"][0]["data"]["bars"][0]
        self.assertEqual(bar, result["sources"][0]["bars"][0])
        self.assertEqual(bar["beats"]["스네어"], [4.125])
        self.assertEqual(bar["동시타"], {"닫힌 하이햇 + 킥": {"횟수": 1, "박": [1]}})
        self.assertEqual((bar["attacks"], bar["distinct_onsets"]), (4, 3))
        self.assertEqual(result["sources"][0]["clip"]["spans"][0]["start"]["bar"], 0)
        self.assertEqual(self.retrieve("inspect_score_part")["evidence"][0]["data"]["active_measures"], 5)

    def test_player_keeps_chords_drum_hits_and_lyrics_on_one_clock(self):
        def piano(step):
            return {"type": "note", "offset": 0, "duration": 4, "pitch": {"step": step, "octave": 4}}
        staves = {
            "keys": ("piano", [piano("C"), piano("E"), piano("C")]),
            "d": ("drums", [{"type": "note", "offset": 0, "duration": 1, "midiUnpitched": n}
                            for n in (36, 42, 38)]),
            "v": ("vocals", [{**piano("G"), "lyric": {"text": "솔"}}]),
        }
        model = {"defaults": {"divisions": 4, "tempo": 120}, "parts": [
            {"id": key, "measures": [{"number": 1, "events": events}, {"number": 2, "events": []}]}
            for key, (_, events) in staves.items()]}
        ref = {"song_id": "track", "score_id": "trio", "model_sha": "sha", "model_id": "trio", "title": "합주",
               "parts": [{"id": key, "instrument": kind, "name": key} for key, (kind, _) in staves.items()]}
        store_model(self.db, ref, encode_bars(model, ref), analyze_model(model, ref))
        video = Mock()
        video.fetch_score_video.return_value = {"videoId": "rec", "timetable": {
            "identity": {"scoreId": "trio", "modelId": "trio", "sourceModelSha256": "sha",
                         "recording": {"id": "rec"}},
            "points": [{"targetId": f"visit-{n}-source-{n}|beat:0", "scoreSeconds": 2*n, "videoSeconds": 5 + 3*n}
                       for n in range(2)]}}
        result = load_score_clip(self.db, video, "track", None, tracks=True)
        self.assertIsNone(result["clip"])
        performance = result["performance"]
        self.assertEqual(performance["selected"], "v")
        parts = {p["id"]: p["events"] for p in performance["parts"]}
        self.assertEqual(parts["v"], [[5, 5.75, 67, "1", "솔"]])
        self.assertEqual(parts["keys"], [(5, 5.75, 60, "1"), (5, 5.75, 64, "1")])
        self.assertEqual(len(parts["d"]), 1)
        self.assertCountEqual(parts["d"][0][2], ["킥", "닫힌 하이햇", "스네어"])
        self.assertEqual(parts["d"][0][0], 5)
        drums = next(p for p in performance["parts"] if p["id"] == "d")
        self.assertEqual(len(drums["measures"]), 2)
        self.assertEqual(len(drums["measures"][0]["hits"][0][1]), 3)
        self.assertEqual(drums["measures"][1]["time"], 2)
        self.assertEqual(performance["bars"], [[5, 8, "1"]])
        query = {"score_id": "trio", "spans": [{"start": {"bar": 0, "q": 0, "part_id": "keys"}}]}
        # A general section marker can be written on any staff.
        with patch("score_video.notated_openings", return_value=[]):
            for preferred, expected in [(None, "v"), ("d", "d"), ("keys", "keys"), ("unknown", "v")]:
                request = {**query, "preferred_part": preferred}
                data = load_score_clip(self.db, video, "track", request, tracks=True)
                self.assertEqual(data["performance"]["selected"], expected)
                self.assertEqual(data["clip"]["start"], 5)
        video.fetch_score_video.return_value["timetable"]["identity"]["recording"]["id"] = "other"
        self.assertNotIn("performance", load_score_clip(self.db, video, "track", None, tracks=True))

    def test_player_uses_standard_staff_even_when_tab_pitch_and_order_differ(self):
        def note(staff, step, octave):
            return {"type": "note", "staff": staff, "offset": 0, "duration": 4,
                    "pitch": {"step": step, "octave": octave}}

        regular = {"type": "regular", "clef": {"sign": "G"}}
        tab = {"type": "alternate", "clef": {"sign": "TAB"}}
        layout = [
            ("b", "bass", [regular, tab], [note(1, "D", 2), note(2, "E", 1)]),
            ("g1", "guitar", [regular, tab], [note(1, "C", 4), note(1, "E", 4), note(2, "D", 3)]),
            ("g2", "guitar", [tab, regular], [note(1, "D", 3), note(2, "A", 4)]),
            ("p", "piano", [regular, regular], [note(1, "C", 4), note(2, "C", 3)]),
        ]
        model = {"defaults": {"divisions": 4, "tempo": 120},
                 "partList": [{"id": key, "instrument": kind, "staves": staves}
                              for key, kind, staves, _ in layout],
                 "parts": [{"id": key, "measures": [{"number": 1, "events": events}]}
                           for key, _, _, events in layout]}
        ref = {"song_id": "track", "score_id": "staff", "model_sha": "sha",
               "model_id": "m", "title": "악보", "parts": []}
        store_model(self.db, ref, encode_bars(model, ref), analyze_model(model, ref))
        video = Mock()
        video.fetch_score_video.return_value = {"videoId": "rec", "timetable": {
            "identity": {"scoreId": "staff", "modelId": "m", "sourceModelSha256": "sha",
                         "recording": {"id": "rec"}},
            "points": [{"targetId": "visit-0-source-0|beat:0", "scoreSeconds": 0, "videoSeconds": 5},
                       {"targetId": "score-end", "scoreSeconds": 2, "videoSeconds": 7}]}}
        query = {"score_id": "staff", "spans": [{"start": {"bar": 0, "q": 0}}]}

        def displayed():
            data = load_score_clip(self.db, video, "track", query, tracks=True)
            return {part["id"]: [e[2] for e in part["events"]] for part in data["performance"]["parts"]}

        expected = {"b": [38], "g1": [60, 64], "g2": [69], "p": [60, 48]}
        with patch("score_video._read_score_model", return_value=model) as fetch:
            self.assertEqual(displayed(), expected)
            fetch.assert_not_called()
            with self.db.connection() as conn:
                conn.execute("UPDATE score_parts SET tab_staves=NULL WHERE score_id='staff'")
            self.assertEqual(displayed(), expected)
            self.assertEqual(displayed(), expected)
            fetch.assert_called_once()

    def test_agent_compares_real_changes_across_songs_and_retains_both_clips(self):
        tool = "search_similar_progressions"
        for song, progression in [("track", "CFGD"), ("other", "GCDA")]:
            measures = [{"number": i, "events": [{"type": "chord", "offset": 0, "kind": "major",
                                                   "root": {"step": step}}]}
                        for i, step in enumerate(progression, 1)]
            model = {"defaults": {"divisions": 4, "tempo": 120}, "parts": [{"id": "p", "measures": measures}]}
            ref = {"song_id": song, "score_id": "chords", "model_sha": "sha", "model_id": song, "title": "합주",
                   "parts": [{"id": "p", "instrument": "piano", "name": "건반"}]}
            store_model(self.db, ref, encode_bars(model, ref), analyze_model(model, ref))
        history = [{"question": "테스트곡 후렴", "answer": "후렴을 들었어요.", "songs": ["track"]}]
        self.models.select_song_tools.side_effect = [
            call(1, tool, song="track", plan=[tool]),
            {"content": "다른곡의 G → C → D → A [1]는 테스트곡의 C → F → G → D [2]와 비슷해요."}]
        result = SongAgent(self.catalog, self.models).run("코드 진행 비슷한 노래 찾아봐.", history=history)
        self.assertEqual(result["answer_origin"], "generated")
        self.assertEqual(result["used_tools"], [tool])
        self.assertEqual([s["id"] for s in result["sources"]], ["other", "track"])
        self.assertEqual([s["id"] for s in result["song_scores"]], ["other"])
        base, candidate = result["comparison"]["pairs"][0]
        self.assertEqual((base["id"], candidate["id"]), ("track", "other"))
        self.assertEqual([c[0] for c in base["chords"]], list("CFGD"))
        self.assertEqual([c[0] for c in candidate["chords"]], list("GCDA"))
        self.assertEqual(base["clip"]["spans"][0]["end"]["q"], 4)
        for source in result["sources"]:
            self.assertEqual(source["clip"]["spans"][0]["end"]["bar"], 3)
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": tool, "arguments": {"song": "track"}}}
        mcp = respond(request, self.tools)["result"]["structuredContent"]
        self.assertEqual(mcp["song_scores"], result["song_scores"])
        self.assertFalse(self.tools.call(tool, {"song": "track", "length": 4}, origin="mcp")["ok"])
        self.assertTrue(self.tools.call(tool, {"song": "unknown"}, origin="mcp")["data"]["insufficient"])

    def test_pattern_uses_real_bar_labels_nonoverlap_and_same_meter(self):
        result = self.retrieve("search_score_patterns", start_bar=7, length=2)
        data = result["evidence"][0]["data"]["comparison"]
        self.assertTrue(data["identical_indexed_vectors"])
        self.assertEqual(data["ranges"], ["7–8마디", "11–12마디"])
        self.assertEqual(data["mean_cosine"], 1)
        fixed = self.retrieve("search_score_patterns", start_bar=7, target_bar=10, length=1)
        self.assertLess(fixed["evidence"][0]["data"]["comparison"]["mean_cosine"], 1)
        self.assertTrue(self.retrieve("search_score_patterns", start_bar=9, length=1)["insufficient"])
        self.assertTrue(self.retrieve("search_score_patterns", start_bar=7, length=4)["insufficient"])
        other = self.retrieve("search_score_patterns", start_bar=7, length=2, target_song="다른곡")
        self.assertEqual([s["id"] for s in other["sources"]], ["track", "other"])
        with self.db.connection() as conn:
            conn.execute("UPDATE score_bars SET meter_beats=3 WHERE song_id='other'")
        self.assertTrue(self.retrieve("search_score_patterns", start_bar=7, length=2, target_song="다른곡")["insufficient"])

    def test_catalog_drums_selects_playable_pairs_with_tempo_and_preserves_a(self):
        install(self.db, "slow", "느린곡", [1, 2])
        from score_analysis import pack, unpack
        with self.db.connection() as conn:
            bars = unpack(conn.execute("SELECT timeline FROM score_analyses WHERE song_id='slow'").fetchone()[0])
            for measure in bars:
                measure["seconds"] *= 2
                measure["segments"][0][2] /= 2
            conn.execute("UPDATE score_analyses SET timeline=? WHERE song_id='slow'", (pack(bars),))
        search = "search_similar_drum_patterns"
        arguments = dict(song="테스트곡", start_bar=7, length=2)
        response = self.tools.call(search, arguments, origin="mcp")
        self.assertTrue(response["ok"])
        result = response["data"]
        self.assertEqual([r["id"] for r in result["song_scores"]], ["other", "slow"])
        self.assertEqual(result["comparison"]["kind"], "pattern")
        first, second = result["comparison"]["pairs"]
        self.assertEqual(first[0]["id"], second[0]["id"])
        self.assertEqual([s["range"] for s in first], ["7–8마디", "31–32마디"])
        self.assertEqual(second[1]["bpm"], 60)
        for source in first:
            span = source["clip"]["spans"][0]
            self.assertEqual((span["start"]["bar"], span["end"]["bar"], span["end"]["q"]), (0, 1, 4))
            self.assertEqual(source["extra_hits"], [])
            self.assertEqual(source["clip"]["preferred_part"], "d")
        book = EvidenceBook()
        book.add("R1", search, result)
        self.assertTrue(book.problem({"answer": "한 곡만 [2]"}))
        reply = book.finish({"answer": "다른곡 [2]과 테스트곡 [1]을 비교했어요."})
        self.assertEqual([s["id"] for s in reply["comparison"]["pairs"][0]], ["track", "other"])
        self.assertFalse(self.tools.call(search, {**arguments, "length": 0}, origin="mcp")["ok"])
        self.assertTrue(self.tools.call(search, {**arguments, "start_bar": 9}, origin="mcp")["data"]["insufficient"])

    def test_pair_keeps_target_when_only_one_title_matches_literally(self):
        for a, b in (("track", "other"), ("other", "track")):
            self.models.select_song_tools.side_effect = [
                call(1, "search_score_patterns", song=a, part="drums", target_song=b, length=2)]
            data = SongAgent(self.catalog, self.models).run("외국어발음이랑 다른곡 드럼 라인 유사도는?")
            self.assertEqual([s["id"] for s in data["comparison"]["pairs"][0]], [a, b])
            self.assertIn("유사도", data["answer"])
        result = self.retrieve("search_score_patterns", target_song="없는 곡", length=2)
        self.assertTrue(result["insufficient"])
        self.assertFalse(result["sources"])

    def test_rhythm_followup_keeps_original_and_compares_guitar_onsets(self):
        name = "search_similar_rhythms"
        query = dict(song="테스트곡", part="guitar", start_bar=7, length=2)
        # Existing drums must not be returned when the requested instrument is absent.
        self.assertTrue(self.tools.call(name, query, origin="mcp")["data"]["insufficient"])
        with self.db.connection() as conn:
            conn.execute("UPDATE score_parts SET instrument='guitar', name='Electric Guitar'")
            conn.execute("UPDATE score_bars SET percussion_vector=NULL")
        self.models.generate.return_value = "REDO"
        self.models.select_song_tools.side_effect = [
            call(1, name, part="guitar", start_bar=7, length=2),
            {"content": "테스트곡 [1]과 다른곡 [2]의 기타 리듬이 닮았어요."}]
        previous = {"question": "드럼이 비슷한 곡은?", "answer": "이전 드럼 비교",
                    "songs": ["other"], "comparison": {"kind": "pattern", "pair": ["track", "other"]}}
        result = SongAgent(self.catalog, self.models).run("기타 리듬이 비슷한 곡은?", history=[previous])
        self.assertEqual(result["used_tools"], [name])
        pair = result["comparison"]["pairs"][0]
        self.assertEqual([s["id"] for s in pair], ["track", "other"])
        self.assertTrue(all("Guitar" in s["label"] and "extra_hits" not in s for s in pair))
        raw = self.tools.call(name, query, origin="mcp")["data"]
        self.assertEqual(raw["evidence"][0]["data"]["마디별 시작 시점 수"], [3, 3])
        self.assertTrue(self.tools.call(name, {**query, "start_bar": 9}, origin="mcp")["data"]["insufficient"])

    def test_pattern_marks_extra_hits_without_losing_simultaneous_instruments(self):
        result = self.retrieve("search_score_patterns", start_bar=7, length=1,
                               target_song="다른곡", target_bar=32)
        left, right = result["comparison"]["pairs"][0]
        self.assertEqual([s["range"] for s in (left, right)], ["7마디", "32마디"])
        self.assertEqual(left["extra_hits"], [["7", 2, "스네어", 4.125]])
        self.assertEqual(right["extra_hits"], [["32", 2, "스네어", 4.25]])
        self.assertEqual(result["evidence"][0]["data"]["구간 전체 합계로 같은 악기와 박에 일치한 타격 수"], 3)
        self.assertNotIn("comparison", self.retrieve("search_score_patterns", start_bar=7, length=2))

    def test_matching_tablature_is_not_a_second_attack(self):
        measures = [{"number": 1, "events": [
            {"type": "note", "pitch": {"step": pitch, "octave": 3}, "offset": 0, "staff": staff, "duration": 1}
            for staff, pitch in ((1, "C"), (2, "C"), (1, "G"))]}]
        model = {"parts": [{"id": "b", "measures": measures}]}
        ref = {"song_id": "track", "score_id": "other", "parts": [{"id": "b", "instrument": "bass"}]}
        _, bars = encode_bars(model, ref)
        row = dict(zip(("divisions", "meter_beats", "meter_beat_type", "duration"), bars[0][6:10]))
        row.update(bar_label="1", percussion_vector=None, event_timing=bars[0][-1])
        info = note_data(row)
        self.assertEqual((info["attacks"], info["distinct_onsets"]), (2, 1))
        self.assertEqual(info["beats"], {"C3": [1], "G3": [1]})

    def test_drum_windows_group_simultaneous_hits_and_exclude_right_boundary(self):
        times = [0, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 3.5, 4, 4.5]
        events = [Onset(t, {}, {}, ["킥"] * 5 if t == 0 else ["스네어"]) for t in times]
        windows = time_windows(events, 5)
        self.assertEqual(windows["hits"], (0, 1, 1))
        self.assertEqual(windows["speed"], (1, 5, 1))
        self.assertEqual(windows["sustain"], (1, 11, 4))
        self.assertNotIn("sustain", time_windows(events, 3))

    def test_drum_clock_keeps_subslot_offsets_and_tempo_changes(self):
        with self.db.connection() as conn:
            row = dict(conn.execute("SELECT * FROM score_bars WHERE song_id='track' AND bar_index=0").fetchone())
        bar = {"quarters": 4, "seconds": 3, "segments": [[0, 0, 120], [2, 1, 60]]}
        events, boundaries = timed_onsets([row, row], [bar, bar])
        self.assertEqual(boundaries, [0, 3, 6])
        self.assertEqual([e.seconds for e in events], [0, .25, 2.125, 3, 3.25, 5.125])
        self.assertCountEqual(events[0].voices, ["킥", "닫힌 하이햇"])

    def test_lull_across_the_second_boundary_lowers_sustained_rate(self):
        # Both have 2 attacks in each fixed second, but the second has a 1.6s rest.
        self.assertEqual(moving_floor([0, .5, 1, 1.5, 2, 2.5, 3, 3.5]), 2)
        self.assertEqual(moving_floor([0, .2, 1.8, 1.9, 2, 2.5, 3, 3.5]), 0)

    def test_pattern_candidate_uses_rhythm_vectors_with_equal_attack_counts(self):
        with self.db.connection() as conn:
            rows = conn.execute("SELECT * FROM score_bars WHERE song_id='track' ORDER BY bar_index").fetchall()
        bars = [rows[0], rows[0], rows[1], rows[0]]
        timeline = [{"seconds": 2, "quarters": 4, "beat_quarters": 1}] * len(bars)
        # Offsets 25 and 26 (out of 32) fall in different slots. Counts are identical.
        windows, patterns = pattern_windows(bars, timeline, [0, 3, 6, 9, 12])
        self.assertEqual(windows["rarity"], (6, 9, None))
        self.assertEqual(windows["change"], (6, 9, None))
        self.assertLess(patterns[2][1], 1)
        self.assertEqual(patterns[1][1], 1)
        timeline[2] = {**timeline[2], "quarters": 1}
        self.assertFalse(pattern_windows(bars, timeline, [0, 3, 6, 9, 12])[0])

    def test_agent_inspects_one_candidate_and_keeps_its_edition(self):
        def choose(messages, offered, *, required):
            results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
            if not results:
                return call(1, "search_score_difficulty", part="drums", order="hard")
            if len(results) == 1:
                self.assertTrue(required)
                self.assertFalse(results[0]["sources"])
                keys = [k for d in results[0]["candidates"] for k in d["focus"]]
                self.assertNotIn("rarity", keys)
                self.assertIn("change", keys)
                return call(2, "get_drum_passage", focus="change")
            self.assertEqual(results[-1]["part_scope"], results[0]["part_scope"])
            self.assertNotIn("candidates", results[0])
            self.assertEqual(offered, [])
            self.assertIn("연주 순서", results[-1]["sources"][0]["facts"])
            return {"content": "직전 마디와 다른 리듬을 연습해 보세요. [1]"}
        self.models.select_song_tools.side_effect = choose
        result = SongAgent(self.catalog, self.models).run("테스트곡 드럼 패턴이 바뀌는 부분 들려줘")
        self.assertEqual(result["used_tools"], ["search_score_difficulty", "get_drum_passage"])
        self.assertEqual([step["cited"] for step in result["steps"]], [False, True])
        source, = result["sources"]
        self.assertIn("직전 마디", source["label"])
        self.assertEqual(source["clip"]["score_id"], "edition")
        self.assertEqual(len(source["drum_pattern"]["onsets"]), 3)

    def test_vocal_question_uses_the_chosen_passage_across_mcp_and_agent(self):
        measures = [{"number": i, "events": [
            {"type": "note", "offset": j * 4, "duration": 4, "pitch": {"step": pitch, "octave": 4}}
            for j, pitch in enumerate(notes)]} for i, notes in enumerate(("CCCC", "DDDD", "AABB"), 1)]
        model = {"defaults": {"divisions": 4, "tempo": 120}, "parts": [{"id": "v", "measures": measures}]}
        ref = {"song_id": "track", "score_id": "voice", "model_sha": "sha", "model_id": "v", "title": "보컬",
               "parts": [{"id": "v", "instrument": "vocals", "name": "보컬"}]}
        store_model(self.db, ref, encode_bars(model, ref), analyze_model(model, ref))
        def choose(messages, tools, *, required):
            results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
            if not results:
                # Replay a planner that mistook a vocal challenge for a solo.
                return call(1, "search_score_solo", part="vocals", focus="difficulty", plan=["search_score_solo"])
            if len(results) == 1:
                self.assertTrue(required)
                self.assertEqual([t["function"]["name"] for t in tools], ["get_vocal_passage"])
                self.assertEqual(tools[0]["function"]["parameters"]["required"], ["focus"])
                self.assertIn(["tessitura"], [c["focus"] for c in results[0]["candidates"]])
                return call(2, "get_vocal_passage", focus="tessitura")
            self.assertEqual(results[1]["part_scope"], results[0]["part_scope"])
            self.assertNotIn("candidates", results[0])
            self.assertEqual(tools, [])
            return {"content": "3마디에서 고음을 연이어 불러야 해요. [1]"}
        self.models.select_song_tools.side_effect = choose
        result = SongAgent(self.catalog, self.models).run("테스트곡 부르기 어려운 부분 찾아줘.")
        self.assertEqual(result["steps"][0]["passage_scope"], "PART")
        self.assertEqual(result["steps"][0]["plan"], ["search_score_difficulty", "get_vocal_passage"])
        self.assertEqual(result["answer_origin"], "generated")
        self.assertEqual(result["used_tools"], ["search_score_difficulty", "get_vocal_passage"])
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "get_vocal_passage", "arguments": {
                       "song": "track", "score_id": "voice", "part_id": "v", "focus": "tessitura"}}}
        data = respond(request, self.tools)["result"]["structuredContent"]
        self.assertEqual(data["sources"], result["sources"])
        self.assertEqual(len(result["sources"][0]["vocal_pattern"]["notes"]), 4)
        self.assertEqual(result["sources"][0]["clip"]["score_id"], "voice")

    def test_solo_without_evidence_cannot_turn_into_difficulty_or_play_a_clip(self):
        plan = ["resolve_songs", "inspect_score_part", "search_score_solo"]
        self.models.generate.return_value = "SOLO"
        self.models.select_song_tools.side_effect = [call(1, "search_score_solo", part="drums", plan=plan)]
        result = SongAgent(self.catalog, self.models).run("테스트곡에서 드럼만 연주하는 부분")
        self.assertEqual(result["used_tools"], ["search_score_solo"])
        self.assertEqual(result["answer_origin"], "insufficient")
        self.assertFalse(result["sources"])
        self.assertFalse(result["song_scores"])
        self.assertFalse(result.get("agent_errors"))
        self.assertNotIn("연타", result["answer"])
        self.assertEqual(self.models.select_song_tools.call_count, 1)
        self.assertFalse(self.tools.call("search_score_solo", {"song": "track"}, origin="mcp")["ok"])

    def test_an_earlier_answer_cannot_introduce_a_solo_into_a_new_part_search(self):
        history = [{"question": "테스트곡 부르기 어려운 부분 찾아줘.", "answer": "보컬 솔로 후보예요.",
                    "songs": ["track"]}]
        self.models.generate.return_value = "PART"
        self.models.select_song_tools.side_effect = [
            call(1, "search_score_solo", song="track", part="drums", focus="difficulty",
                 plan=["search_score_solo"]),
            call(2, "get_drum_passage", focus="speed"),
            {"content": "드럼 연타를 이어 가는 구간이에요. [1]"}]
        result = SongAgent(self.catalog, self.models).run("그럼 드럼 어려운 부분은?", history=history)
        self.assertEqual(result["used_tools"], ["search_score_difficulty", "get_drum_passage"])
        self.assertEqual(result["steps"][0]["passage_scope"], "PART")
        self.assertEqual(self.models.generate.call_args.args[1], {"직전 질문": history[0]["question"],
                                                               "현재 질문": "그럼 드럼 어려운 부분은?"})
        self.assertNotIn("search_score_solo", result["steps"][0]["plan"])
        source, = result["sources"]
        self.assertEqual(source["id"], "track")
        self.assertIn("drum_pattern", source)
        self.assertEqual(source["clip"]["spans"][0]["start"]["part_id"], "d")

    def test_invalid_scope_cannot_narrow_the_search_to_a_solo(self):
        self.models.generate.return_value = "invalid"
        invalid = call(1, "search_score_solo", song="track", part="drums", focus="difficulty")
        self.models.select_song_tools.return_value = invalid
        result = SongAgent(self.catalog, self.models).run("테스트곡 드럼 어려운 부분")
        self.assertEqual(self.models.select_song_tools.call_count, 1)
        self.assertEqual(result["answer_origin"], "clarification")
        self.assertFalse(result["used_tools"])
        self.assertFalse(result["sources"])

    def test_an_overview_first_note_never_becomes_a_missing_solo(self):
        self.models.generate.return_value = "SOLO"
        self.models.select_song_tools.side_effect = [
            call(1, "inspect_score_part", part="drums", plan=["inspect_score_part", "search_score_solo"]),
            call(2, "search_score_solo", part="drums")]
        result = SongAgent(self.catalog, self.models).run("테스트곡 드럼 솔로")
        self.assertTrue(result["steps"][0]["sources"])
        self.assertTrue(result["insufficient"])
        self.assertFalse(result["sources"])
        self.assertFalse(any(step["cited"] for step in result["steps"]))

    def test_mcp_drum_passage_validation_and_missing_edition(self):
        args = {"song": "track", "score_id": "edition", "part_id": "d", "focus": "hits"}
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "get_drum_passage", "arguments": args}}
        result = respond(request, self.tools)["result"]["structuredContent"]
        self.assertEqual(len(result["sources"]), 1)
        self.assertEqual(result["evidence"][0]["data"]["동시타 포함 타수"], 4)
        args["score_id"] = "wrong"
        self.assertTrue(respond(request, self.tools)["result"]["structuredContent"]["insufficient"])
        args["focus"] = "not-a-measurement"
        self.assertTrue(respond(request, self.tools)["result"]["isError"])

    @patch("score_retrieval.fetch_score_marks")
    def test_section_end_is_before_next_mark_even_with_silent_bars(self, marks):
        marks.return_value = ([{"loc": {"bar": i, "q": 0}, "label": label}
                               for i, label in ((0, "Intro"), (3, "Verse"))], [])
        with patch.dict(os.environ, {"SONG_SOURCE_BASE_URL": "https://fixture.invalid"}):
            sections = self.retrieve("inspect_score_part")["evidence"][0]["data"]["sections"]
        self.assertEqual([s["range"] for s in sections], ["7–9마디", "10–12마디"])

    def test_artist_scope_survives_omitted_tool_arguments(self):
        with self.db.connection() as conn:
            conn.execute("UPDATE songs SET artist='유다빈밴드' WHERE id='other'")
        self.models.select_song_tools.side_effect = [
            call(1, "search_score_difficulty", part="drums", order="easy"),
            {"content": "이 아티스트의 드럼 악보를 확인했어요. [1]"}]
        result = SongAgent(self.catalog, self.models).run("유다밴 드럼 쉬운 곡 추천")
        self.assertEqual([s["id"] for s in result["song_scores"]], ["other"])
        self.assertEqual(result["steps"][0]["query"]["artist"], "유다빈밴드")

    def test_intro_keeps_the_resolved_score_and_zero_video_time(self):
        with self.db.connection() as conn:
            conn.execute("UPDATE songs SET title='Drowning' WHERE id='track'")
        self.models.select_song_tools.side_effect = [
            call(1, "resolve_songs", name="Drowning", plan=["resolve_songs", "search_score_section"]),
            call(2, "search_score_section", song="track", section="intro"),
            {"content": "악보가 시작하는 7마디 1박부터 들을 수 있어요. [1]"},
        ]
        result = SongAgent(self.catalog, self.models).run("드라우닝 인트로")
        self.assertEqual(result["answer_origin"], "generated")
        self.assertEqual(result["mode"], "score_section")
        self.assertEqual(result["steps"][-1]["query"], {"song": "track", "section": "intro"})
        self.assertEqual([s["cited"] for s in result["steps"]], [False, True])
        source, = result["sources"]
        self.assertEqual(source["id"], "track")
        video = Mock()
        video.fetch_score_video.return_value = {"videoId": "rec", "timetable": {
            "identity": {"scoreId": "edition", "modelId": "model", "sourceModelSha256": "sha",
                         "recording": {"id": "rec"}},
            "points": [{"targetId": "visit-0-source-0|beat:0", "scoreSeconds": 0, "videoSeconds": 0}]}}
        clip = load_score_clip(self.db, video, source["id"], source["clip"])["clip"]
        self.assertEqual((clip["bar_label"], clip["playback_start"], clip["end"]), ("7", 0, None))

    def test_unresolved_title_cannot_implicitly_expand_to_catalog(self):
        self.models.select_song_tools.side_effect = [
            call(1, "resolve_songs", name="미등록곡"),
            call(2, "search_score_difficulty", part="vocals", order="hard"),
            {"content": json.dumps({"clarification": "곡 제목을 확인해 주세요."})},
        ]
        result = SongAgent(self.catalog, self.models).run("미등록곡 보컬 난이도")
        self.assertFalse(result["sources"])
        self.assertEqual(result["steps"][1]["error"]["code"], "missing_scope")
        self.assertEqual(result["answer_origin"], "clarification")

    def test_explicit_catalog_difficulty_still_compares_songs(self):
        self.models.select_song_tools.side_effect = [
            call(1, "search_score_difficulty", part="drums", order="hard", scope="catalog"),
            {"content": "전체 곡에서 드럼 타수를 확인했어요. [1]"},
        ]
        result = SongAgent(self.catalog, self.models).run("전체 곡 중 드럼이 어려운 곡 추천")
        self.assertEqual({row["id"] for row in result["song_scores"]}, {"track", "other"})
        self.assertEqual(result["steps"][0]["query"]["scope"], "catalog")

    def test_late_catalog_search_cannot_replace_the_song_or_mix_in_other_sources(self):
        # Replay the six calls that previously replaced the heading with a catalog winner.
        self.models.select_song_tools.side_effect = [
            call(1, "search_score_difficulty", part="drums", song="테스트곡"),
            call(2, "get_drum_passage", focus="hits"),
            call(3, "get_score_bars", part="drums", start_bar=7),
            call(4, "get_drum_passage", focus="change"),
            call(5, "search_score_difficulty", scope="catalog", part="drums", order="easy"),
            call(6, "inspect_score_part", song="다른곡", part="drums"),
            {"content": "리듬 연습은 여기서 시작해 보세요. [1][2][3][4]"},
        ]
        result = SongAgent(self.catalog, self.models).run("테스트곡 드럼 난이도")
        self.assertEqual([s["id"] for s in result["song_scores"]], ["track"])
        self.assertEqual({s["id"] for s in result["sources"]}, {"track"})
        self.assertEqual(result["mode"], "score_section")
        self.assertTrue(all(step["query"].get("song") == "track" for step in result["steps"]))
        self.assertNotIn("scope", result["steps"][4]["query"])
        self.assertEqual(result["answer_origin"], "generated")

    def test_cross_song_request_keeps_other_songs_available(self):
        self.models.select_song_tools.side_effect = [
            call(1, "search_score_difficulty", part="drums", order="easy", scope="catalog",
                 catalog_request="다른 곡도 추천"),
            {"content": "다른 곡의 드럼도 확인했어요. [1]"},
        ]
        result = SongAgent(self.catalog, self.models).run("테스트곡 말고 다른 곡도 추천")
        self.assertEqual({s["id"] for s in result["song_scores"]}, {"track", "other"})

    def test_first_cited_source_controls_the_heading_even_with_a_secondary_ranking(self):
        book = EvidenceBook()
        book.add("R1", "get_score_bars", self.retrieve("get_score_bars", start_bar=7))
        ranking = {"answer": "비교할 곡 [1]", "insufficient": False, "mode": "score",
                   "song_scores": [{"id": i, "title": i, "artist": "밴드"} for i in ("other", "track")],
                   "sources": [{"id": "other", "title": "other", "label": "[1] 다른 곡"}]}
        book.add("R2", "search_score_difficulty", ranking)
        result = book.finish({"answer": "이 곡을 기준으로 [1] 다른 곡도 확인했어요. [2]"})
        self.assertEqual(result["mode"], "score_section")
        self.assertEqual(result["song_scores"][0]["id"], result["sources"][0]["id"])
        self.assertEqual(result["song_scores"][0]["id"], "track")
        self.assertEqual(book.finish({"answer": "추천은 이 곡이에요. [2]"})["song_scores"], ranking["song_scores"])

    def test_single_resolved_song_survives_omitted_song_argument(self):
        self.models.select_song_tools.side_effect = [
            call(1, "resolve_songs", name="테스트곡"),
            call(2, "get_score_bars", part="drums", start_bar=7),
            {"content": "7마디에서 킥이 나와요. [1]"},
        ]
        result = SongAgent(self.catalog, self.models).run("테스트 곡 드럼 첫 마디 알려줘")
        self.assertEqual(result["steps"][1]["query"]["song"], "track")
        self.assertEqual(result["sources"][0]["id"], "track")

    def test_mcp_contract_and_boundaries(self):
        args = {"part": "drums", "song": "track", "start_bar": 7}
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "get_score_bars", "arguments": args}}
        payload = respond(request, self.tools)["result"]["structuredContent"]
        self.assertIn("킥", payload["evidence"][0]["data"]["bars"][0]["beats"])
        for length in [None, 0, 9, True]:
            args["length"] = length
            self.assertTrue(respond(request, self.tools)["result"]["isError"])
        for fields in [{"start_bar": 1}, {"start_bar": 12, "length": 2}, {"part": "piano", "start_bar": 7}]:
            self.assertTrue(self.retrieve("get_score_bars", **fields)["insufficient"])

    def test_follow_up_reads_selected_pattern_and_renumbers_only_cited_sources(self):
        def choose(messages, offered, *, required):
            observations = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
            if not observations:
                self.assertTrue(required)
                return call(1, "search_score_patterns", part="drums", start_bar=7, length=2,
                            plan=["search_score_patterns", "get_score_bars"])
            if len(observations) == 1:
                self.assertTrue(required)
                self.assertEqual(observations[0]["pending"], ["get_score_bars"])
                second = observations[0]["sources"][1]["facts"]["comparison"]["ranges"][1]
                return call(2, "get_score_bars", part="drums", start_bar=int(second.split("–")[0]))
            self.assertFalse(required)
            self.assertEqual(observations[1]["sources"][0]["facts"]["bars"][0]["counts"]["킥"], 2)
            return {"content": "스네어가 4.125박에 들어옵니다. [3] 앞의 리듬과 일치합니다. [1][2]"}
        self.models.select_song_tools.side_effect = choose
        result = SongAgent(self.catalog, self.models).run("테스트곡 드럼을 설명해 줘")
        self.assertEqual(result["answer_origin"], "generated")
        self.assertIn("4.125박에 들어옵니다. [1]", result["answer"])
        self.assertIn("11마디", result["sources"][0]["label"])
        self.assertEqual(result["used_tools"], ["search_score_patterns", "get_score_bars"])
        with self.db.connection() as conn:
            steps = json.loads(conn.execute("SELECT steps FROM agent_runs").fetchone()[0])
        self.assertTrue(all(s["cited"] for s in steps))
        self.assertEqual(steps[1]["query"]["start_bar"], 11)

    def test_single_tool_generation_and_repair_of_unverified_measurement(self):
        self.models.select_song_tools.side_effect = [
            call(1, "get_score_bars", part="drums", start_bar=7),
            {"content": "한 마디에 777타가 나옵니다. [1]"}]
        self.models.revise_song_answer.return_value = "킥과 하이햇이 함께 시작합니다. [1]"
        result = SongAgent(self.catalog, self.models).run("테스트곡 7마디를 읽어 줘")
        self.assertEqual(result["answer"], "킥과 하이햇이 함께 시작합니다. [1]")
        self.assertEqual(result["answer_origin"], "generated")
        self.models.revise_song_answer.assert_called_once()

    def test_no_fabricated_source_or_uncited_measurement(self):
        book = EvidenceBook()
        book.add("R1", "get_score_bars", self.retrieve("get_score_bars", start_bar=7))
        book.add("R2", "get_score_bars", self.retrieve("get_score_bars", start_bar=12))
        for text in ["근거 없음", "허구 [99]", "12마디 [1]", "점프 [0]"]:
            result = book.finish({"answer": text})
            self.assertEqual(result["answer_origin"], "evidence")
            self.assertNotIn(text, result["answer"])


if __name__ == "__main__":
    unittest.main()
