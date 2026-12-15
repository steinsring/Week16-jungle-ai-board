import unittest
from unittest.mock import MagicMock, Mock, patch

from score_analysis import note_position, pack
from score_phrases import lyric_openings, score_marks
from drum_passages import Onset
from score_video import (load_score_clip, map_clip, map_events, map_vocal_track,
                         playback_clip, playback_timetable, unmapped_clip_status)
from vocal_passages import Note


def point(visit, bar, elapsed, target="beat:0", *, gap=False):
    return {"targetId": f"visit-{visit}-source-{bar}|{target}", "scoreSeconds": elapsed,
            "videoSeconds": elapsed + 20, "breakBefore": gap}


def location(bar, quarter, note_id=None):
    return note_position("p", bar, quarter, note_id)


def span(bar, start=2, end=3):
    return {"start": location(bar, start), "end": location(bar, end)}


class ScoreVideoTests(unittest.TestCase):
    def setUp(self):
        self.timeline = [{"label": str(i + 1), "quarters": 4, "seconds": 4, "segments": [(0, 0, 60)]}
                         for i in range(4)]
        self.points = [point(i, i, i * 4) for i in range(4)]

    @patch("score_video.notated_openings", return_value=[])
    def test_accepts_published_model_id_as_score_id_when_identity_matches(self, _):
        database = MagicMock()
        connection = database.connection.return_value.__enter__.return_value
        connection.execute.return_value.fetchone.return_value = {
            "model_id": "model", "model_sha": "exact-hash", "timeline": pack(self.timeline),
            "lyrics": "[]", "score_lyrics": pack([]),
        }
        source = Mock()
        identity = {"scoreId": "model", "modelId": "model", "sourceModelSha256": "exact-hash",
                    "recording": {"id": "recording"}}
        video = {"videoId": "recording", "timetable": {"points": self.points, "identity": identity}}
        source.fetch_score_video.return_value = video
        position = {"score_id": "published-edition", "spans": [span(1)]}

        self.assertEqual(load_score_clip(database, source, "song", position)["clip"]["start"], 26)
        source.fetch_score_video.assert_called_with("song", "published-edition")

        for key, wrong in (("scoreId", "other-edition"), ("modelId", "other-model"), ("sourceModelSha256", "other-hash"),
                           ("recording", {"id": "other-recording"})):
            with self.subTest(key=key):
                video["timetable"]["identity"] = {**identity, key: wrong}
                self.assertIsNone(load_score_clip(database, source, "song", position)["clip"])

    def test_preserves_evidence_and_uses_phrase_opening(self):
        opening = lambda evidence: [{"loc": location(0, 1), "kind": "lyric"}]
        result = map_clip({"points": self.points}, self.timeline, [span(1)], opening)
        self.assertEqual((result["start"], result["end"], result["playback_start"]), (26, 27, 21))
        self.assertEqual((result["bar_label"], result["playback_kind"], result["playback_bar_label"]), ("2", "lyric", "1"))

    def test_each_vocal_note_follows_recording_tempo_and_repeats(self):
        note = Note(location(0, 1), location(0, 3), 1, 3, 64, (1, 1))
        anchors = [point(0, 0, 0), dict(point(0, 0, 2, "beat:2"), videoSeconds=21),
                   point(1, 0, 4), point(2, 1, 8)]
        self.assertEqual(map_vocal_track({"points": anchors}, self.timeline, [note]),
                         [[20.5, 22.5, 64, "1"], [25, 27, 64, "1"]])

    def test_sync_skips_notes_crossing_video_edits_and_unmapped_bars(self):
        self.points[1]["breakBefore"] = True
        notes = [Note(location(0, 3), location(1, 1), 3, 5, 63, (1, 1)),
                 Note(location(1, 0), location(1, 2), 4, 6, 65, (1, 1)),
                 Note(location(3, 1), location(3, 3), 13, 15, 67, (1, 1))]
        self.assertEqual(map_vocal_track({"points": self.points}, self.timeline, notes), [[24, 26, 65, "2"]])

    def test_every_drum_hit_survives_all_gaps_in_normal_playback(self):
        # Sparse opening, tempo change in the recording, and another gap after
        # a marked solo. No selected clip or per-song override is required.
        line = [{"label": str(i+1), "quarters": 4, "seconds": 240/185, "segments": [(0, 0, 185)]}
                for i in range(214)]
        anchors = [(106, 135.99891), (122, 146.48857), (123, 147.186), (126, 149.524),
                   (129, 153.205), (131, 155.8), (132, 157.097), (133, 158.395),
                   (145, 169.756), (149, 172.371)]
        raw = {"points": [dict(point(i-1, i-1, (i-1)*240/185, gap=True), videoSeconds=t)
                          for i, t in anchors]}
        active = playback_timetable(raw)
        notes = [Onset(0, location(i, q), location(i, q+.25), ["킥", "스네어"])
                 for i in range(105, 148) for q in (0, 1, 2, 3.75)]
        events = map_events(active, line, notes, drums=True)
        self.assertEqual(sum(len(e[2]) for e in events), 43 * 4 * 2)
        self.assertEqual([e[3] for e in events[::4]], [str(i) for i in range(106, 149)])
        self.assertTrue(all(a[0] < b[0] for a, b in zip(events, events[1:])))
        for measure, t in anchors[:-1]:
            self.assertEqual(events[(measure-106)*4][0], round(t, 3))
        for measure in (120, 125, 130, 133, 146, 147):
            clip = playback_clip(raw, active, line, [span(measure-1, 0, 4)])
            self.assertEqual(clip["start"], events[(measure-106)*4][0])
            self.assertEqual(clip["end"], events[(measure-105)*4][0])
        self.assertTrue(all(p["breakBefore"] for p in raw["points"]))

    def test_score_end_and_mid_beat_are_usable_boundaries(self):
        anchors = [point(0, 0, 0), point(1, 1, 5, "beat:1", gap=True),
                   {"targetId": "score-end", "scoreSeconds": 16, "videoSeconds": 36, "breakBefore": True}]
        active = playback_timetable({"points": anchors})
        notes = [Note(location(i, 0), location(i, 4), 0, 1, 61, (1, 1)) for i in range(4)]
        self.assertEqual(map_vocal_track(active, self.timeline, notes),
                         [[20+4*i, 24+4*i, 61, str(i+1)] for i in range(4)])

    def test_late_attack_in_a_chorus_plays_from_its_bar_but_chorus_starts_at_the_mark(self):
        timeline = [dict(self.timeline[0], label=str(i + 26)) for i in range(10)]
        timetable = {"points": [point(i, i, i * 4) for i in range(len(timeline))]}
        opening = lambda _: [{"loc": location(0, 0), "kind": "section", "label": "Chorus 1"}]
        attack = {"start": location(7, 3.125), "end": location(8, 1)}
        clip = map_clip(timetable, timeline, [attack], opening)
        self.assertEqual((clip["start"], clip["end"]), (51.125, 53))
        self.assertEqual((clip["playback_kind"], clip["playback_bar_label"], clip["playback_start"]),
                         ("bar", "33", 48))
        self.assertNotIn("playback_label", clip)
        chorus = map_clip(timetable, timeline, [{"start": location(0, 0)}], opening)
        self.assertEqual((chorus["playback_kind"], chorus["playback_bar_label"], chorus["playback_start"]),
                         ("section", "26", 20))

    def test_downbeat_after_a_distant_section_uses_one_bar_of_lead_in(self):
        opening = lambda _: [{"loc": location(0, 0), "kind": "section", "label": "Verse"}]
        clip = map_clip({"points": self.points}, self.timeline, [span(2, 0, 1)], opening)
        self.assertEqual((clip["start"], clip["playback_kind"], clip["playback_start"]), (28, "bar", 24))

    def test_a_confirmed_lyric_or_slur_can_span_several_bars(self):
        for kind in ("lyric", "slur"):
            with self.subTest(kind=kind):
                opening = lambda _: [{"loc": location(0, 1), "kind": kind}]
                clip = map_clip({"points": self.points}, self.timeline, [span(2)], opening)
                self.assertEqual((clip["start"], clip["playback_kind"], clip["playback_start"]), (30, kind, 21))

    def test_does_not_cross_timetable_gap(self):
        self.points[1]["breakBefore"] = True
        opening = lambda evidence: [{"loc": location(0, 1), "kind": "slur"}]
        result = map_clip({"points": self.points}, self.timeline, [span(2)], opening)
        self.assertEqual((result["start"], result["playback_kind"], result["playback_start"]), (30, "bar", 28))

    def test_only_identifies_a_gap_when_the_published_bounds_confirm_it(self):
        left, right = point(0, 0, 0), point(3, 3, 12, gap=True)
        timetable = {"points": [left, right]}
        spans = [span(2)]
        self.assertIsNone(map_clip(timetable, self.timeline, spans))
        self.assertEqual(unmapped_clip_status(timetable, self.timeline, spans), {
            "reason": "timetable_gap", "bar_label": "3", "before_bar_label": "1", "after_bar_label": "4",
        })
        right["breakBefore"] = False
        self.assertEqual(unmapped_clip_status(timetable, self.timeline, spans),
                         {"reason": "unmapped", "bar_label": "3"})

    def test_known_point_from_another_occurrence_prevents_global_gap_claim(self):
        left, right = point(0, 0, 0), point(3, 3, 12, gap=True)
        repeat = point(5, 2, 20, "beat:3")
        timetable = {"points": [left, right, repeat], "unmapped": {"breakBeforeRanges": [
            {"leftTargetId": left["targetId"], "rightTargetId": right["targetId"]}
        ]}}
        self.assertEqual(unmapped_clip_status(timetable, self.timeline, [span(2)]),
                         {"reason": "unmapped", "bar_label": "3"})

    def test_missing_beat_interpolates_in_video_time_near_the_attack(self):
        length = 4 * 60 / 185
        timeline = [{"label": str(i + 106), "quarters": 4, "seconds": length, "segments": [(0, 0, 185)]}
                    for i in range(17)]
        left = {**point(105, 0, 135.567567568), "videoSeconds": 135.99891}
        right = {**point(121, 16, 156.324324324, gap=True), "videoSeconds": 146.48857}
        request = {"start": location(14, 3), "end": location(15, 3)}
        sections = lambda _: [{"loc": location(0, 0), "kind": "section", "label": "Bridge 2"}]
        timetable = {"points": [left, right]}
        self.assertIsNone(map_clip(timetable, timeline, [request]))
        active = playback_timetable(timetable)
        clip = playback_clip(timetable, active, timeline, [request], sections)
        self.assertEqual((clip["bar_label"], clip["start"], clip["end"]), ("120", 145.669, 146.325))
        self.assertEqual((clip["playback_bar_label"], clip["playback_kind"]), ("120", "bar"))
        self.assertAlmostEqual(clip["playback_start"], 135.99891 + (146.48857 - 135.99891) * 14/16, places=3)
        self.assertEqual((clip["estimate"]["from_bar"], clip["estimate"]["to_bar"]), ("106", "122"))
        note = Note(request["start"], request["end"], 0, 1, 67, (1, 1))
        self.assertEqual(map_vocal_track(timetable, timeline, [note]), [])
        self.assertEqual(map_vocal_track(active, timeline, [note]), [[145.669, 146.325, 67, "120"]])
        self.assertTrue(timetable["points"][1]["breakBefore"])

    def test_estimate_accounts_for_tempo_changes_and_stays_inside_the_gap(self):
        self.timeline[1].update(seconds=3, segments=[(0, 0, 60), (2, 2, 120)])
        left, right = point(1, 1, 4), point(3, 3, 11, gap=True)
        right["videoSeconds"] = 38
        timetable = {"points": [left, right]}
        opening = lambda _: [{"loc": location(0, 0), "kind": "section"}]
        clip = map_clip(playback_timetable(timetable), self.timeline, [span(2)], opening)
        self.assertEqual((clip["start"], clip["end"], clip["playback_start"]), (34, 36, 30))
        self.assertIsNone(map_clip(playback_timetable(timetable), self.timeline, [span(3)]))

    def test_no_interpolation_backwards_or_between_different_passes(self):
        left, right = point(0, 0, 0), point(3, 3, 12, gap=True)
        for change in ({"videoSeconds": 19}, {"videoSeconds": 20}, {"pass": 2},
                       {"targetId": "visit-4-source-3|beat:0"}):
            with self.subTest(change=change):
                active = playback_timetable({"points": [left, {**right, **change}]})
                self.assertIsNone(map_clip(active, self.timeline, [span(2)]))
        # Each pass interpolates independently, even across a repeated section.
        repeated = [left, right, point(4, 0, 16, gap=True), point(7, 3, 28, gap=True)]
        active = playback_timetable({"points": repeated})
        note = Note(location(2, 0), location(2, 1), 0, 1, 60, (1, 1))
        self.assertEqual(map_vocal_track(active, self.timeline, [note]), [[28,29,60,"3"], [44,45,60,"3"]])

    def test_stretched_score_times_keep_intermediate_bars_and_notes(self):
        active = playback_timetable({"points": [point(0, 0, 0), dict(point(3, 3, 11, gap=True), videoSeconds=26)]})
        self.assertEqual(map_clip(active, self.timeline, [span(2, 2, 4)])["start"], 25)
        self.assertEqual(map_clip(active, self.timeline, [span(2, 2, 4)])["end"], 26)

    def test_exact_alternative_precedes_an_estimate(self):
        database = MagicMock()
        connection = database.connection.return_value.__enter__.return_value
        connection.execute.return_value.fetchone.return_value = {
            "model_id": "model", "model_sha": "sha", "timeline": pack(self.timeline),
            "lyrics": "[]", "score_lyrics": pack([])}
        source = Mock()
        identity = {"scoreId": "edition", "modelId": "model", "sourceModelSha256": "sha",
                    "recording": {"id": "video"}}
        points = [point(0, 0, 0), point(3, 3, 12, gap=True)]
        source.fetch_score_video.return_value = {"videoId": "video", "timetable": {"identity": identity, "points": points}}
        request = {"score_id": "edition", "spans": [{"start": location(2, 0)}, {"start": location(3, 0)}]}
        clip = load_score_clip(database, source, "song", request)["clip"]
        self.assertEqual(clip["start"], 32)
        self.assertNotIn("estimate", clip)
        request["spans"].pop()
        clip = load_score_clip(database, source, "song", request)["clip"]
        self.assertEqual(clip["start"], 28)
        self.assertIn("estimate", clip)
        identity["modelId"] = "unrelated"
        self.assertIsNone(load_score_clip(database, source, "song", request)["clip"])

    def test_does_not_seek_to_first_occurrence_for_repeated_bar(self):
        repeated = [point(i, bar, i * 4) for i, bar in enumerate([0, 1, 2, 1, 2, 3])]
        repeated.append(point(1, 1, 6.5, "beat:2.5", gap=True))
        opening = lambda evidence: [{"loc": location(0, 0), "kind": "section", "label": "Verse 1"}]
        result = map_clip({"points": repeated}, self.timeline, [span(1)], opening)
        self.assertEqual((result["start"], result["playback_kind"], result["playback_start"]), (34, "bar", 32))

    def test_can_play_evidence_with_no_measured_bar_boundary(self):
        anchors = [point(0, 0, 2, "p|start"), point(0, 0, 3, "p|end")]
        evidence = {"start": location(0, 2, "start"), "end": location(0, 3, "end")}
        result = map_clip({"points": anchors}, self.timeline, [evidence])
        self.assertEqual((result["start"], result["playback_kind"], result["playback_start"]), (22, "evidence", 22))

    def test_known_attack_plays_even_when_next_bar_is_missing(self):
        duration = 4 * 60 / 186
        timeline = [{"label": str(i + 226), "quarters": 4, "seconds": duration, "segments": [(0, 0, 186)]}
                    for i in range(5)]
        points = [{**point(i, i, i * duration, gap=i == 4), "videoSeconds": video}
                  for i, video in [(0, 290.62258), (1, 291.9129), (4, 295.78387)]]
        result = map_clip({"points": points}, timeline, [span(1, 0, 4)])
        self.assertEqual((result["bar_label"], result["start"], result["end"]), ("227", 291.913, None))
        self.assertEqual((result["playback_bar_label"], result["playback_start"]), ("226", 290.623))
        self.assertNotIn("estimate", result)

    def test_missing_end_still_uses_a_connected_phrase(self):
        opening = lambda _: [{"loc": location(0, 0), "kind": "section", "label": "Bridge"}]
        evidence = {"start": location(1, 0), "end": location(2, 1)}
        points = self.points[:2]
        result = map_clip({"points": points}, self.timeline, [evidence], opening)
        self.assertEqual((result["start"], result["end"], result["playback_start"]), (24, None, 20))
        self.assertEqual(result["playback_label"], "Bridge")
        points[1]["breakBefore"] = True
        result = map_clip({"points": points}, self.timeline, [evidence], opening)
        self.assertEqual(result["playback_start"], 24)

    def test_start_only_never_overrides_a_complete_alternative_or_invalid_span(self):
        points = self.points[:3]
        partial, complete = span(2, 0, 4), span(0, 1, 3)
        result = map_clip({"points": points}, self.timeline, [partial, complete])
        self.assertEqual((result["start"], result["end"]), (21, 23))
        self.assertIsNone(map_clip({"points": points}, self.timeline, [span(1, 3, 2), span(1, 2, 2)]))

    def test_annotated_section_plays_from_its_start_without_an_estimated_end(self):
        result = map_clip({"points": self.points}, self.timeline, [{"start": location(3, 0)}])
        self.assertEqual((result["start"], result["end"], result["playback_start"]), (32, None, 32))
        self.assertEqual((result["bar_label"], result["playback_kind"]), ("4", "section"))
        self.assertIsNone(map_clip({"points": self.points}, self.timeline, [{"start": location(3, 1)}]))

    def test_aligns_editorial_line_around_the_anchored_note(self):
        notes = [
            [0, 2, location(0, 0, "a"), location(0, 1)],
            [2, 4, location(0, 1, "b"), location(0, 2)],
            [4, 6, location(0, 2, "c"), location(0, 3)],
        ]
        lines = [{"text": "우리 다시 안녕"}]
        evidence = {"start": notes[2][2], "end": notes[2][3]}
        self.assertEqual(lyric_openings([{"text": "우리다시안녕", "notes": notes}], lines, evidence),
                         [{"loc": notes[0][2], "kind": "lyric"}])

    def test_technical_directions_are_not_section_starts(self):
        events = [
            {"type": "direction", "offset": 0, "directionTypes": [{"type": "words", "value": "Bridge"}]},
            {"type": "direction", "offset": 1, "directionTypes": [{"type": "words", "value": "let ring"}]},
            {"type": "note", "offset": 1, "duration": 1, "id": "start", "slurs": [{"type": "start"}]},
            {"type": "note", "offset": 2, "duration": 1, "id": "end", "slurs": [{"type": "stop"}]},
        ]
        model = {"partList": [{"id": "p", "instrument": "vocals"}],
                 "parts": [{"id": "p", "measures": [{"events": events}]}]}
        sections, slurs = score_marks(model)
        self.assertEqual([mark["label"] for mark in sections], ["Bridge"])
        self.assertEqual((slurs[0]["loc"]["note_id"], slurs[0]["end"]["q"]), ("start", 3))


if __name__ == "__main__":
    unittest.main()
