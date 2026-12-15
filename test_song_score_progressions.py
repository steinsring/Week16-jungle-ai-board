import json
import unittest
from unittest.mock import MagicMock, patch
import zlib

from song_score_progressions import degree_pattern, find_score_progression, progression_matches, scan_progression


def chord(step="C", *, offset=0, alter=0, kind="major"):
    return {"type": "chord", "offset": offset, "root": {"step": step, "alter": alter}, "kind": kind}


def measure(index, events, *, part="p", has_harmony=True):
    return {"song_id": "song", "score_id": "edition", "part_id": part, "name": part,
            "bar_index": index, "bar_label": str(index + 1), "divisions": 4,
            "duration": 16, "meter_beat_type": 4, "has_harmony": has_harmony,
            "event_timing": zlib.compress(json.dumps(events).encode())}


class ScoreProgressionTests(unittest.TestCase):
    def test_matches_intervals_transposed_with_original_spelling_and_positions(self):
        bars = [measure(0, [chord("D"), chord("A", offset=8)]), measure(1, [chord("B"), chord("F", alter=1, offset=8)])]
        coverage, matches = scan_progression(bars, degree_pattern([1, 5, 6, 3]))
        self.assertEqual(coverage, {("song", "edition")})
        positions = matches["song"][2]
        self.assertEqual([note.name for note in positions], ["D", "A", "B", "F♯"])
        self.assertEqual((positions[0].location(), positions[-1].location()), ("1마디 1박", "2마디 3박"))

    @patch("song_score_progressions.coded_bars")
    def test_root_match_discloses_extensions_and_inversions_and_plays_final_chord(self, rows):
        dominant = dict(chord("G", kind="dominant"), bass={"step": "B"})
        rows.return_value = [measure(i, [event]) for i, event in enumerate(
            [chord(), dominant, chord("A", kind="minor"), chord("F")])]
        data = find_score_progression(MagicMock(), [{"id": "song", "title": "테스트"}], [1, 5, 6, 4])
        source = data["sources"][0]
        self.assertIn("C → G7/B → Am → F", source["label"])
        self.assertIn("C → G7/B → Am → F", data["answer"])
        self.assertIn("C → G → A → F", data["answer"])
        self.assertEqual(source["clip"]["spans"][0]["end"]["q"], 4)

    def test_retains_distinct_written_repetitions_but_deduplicates_same_instant(self):
        repeated = [measure(0, [chord(), chord(kind="dominant"), chord(offset=4), chord("G", offset=8)])]
        _, matches = scan_progression(repeated, degree_pattern([1, 1, 5]))
        self.assertEqual([note.quarter for note in matches["song"][2]], [0, 1, 2])

    def test_no_chord_and_conflicting_symbols_interrupt_matching(self):
        for interruption in ([chord(kind="none")], [chord("F"), chord("G")], [chord("D", alter=0.5)]):
            bars = [measure(0, [chord()]), measure(1, interruption), measure(2, [chord("G")])]
            _, matches = scan_progression(bars, degree_pattern([1, 5]))
            self.assertFalse(matches)

    def test_retains_held_harmony_but_does_not_bridge_missing_bars_or_parts(self):
        direct = [measure(0, [chord()]), measure(2, [chord("G")])]
        _, held = scan_progression([direct[0], measure(1, []), direct[1]], degree_pattern([1, 5]))
        self.assertIn("song", held)
        for bars in (direct, [direct[0], measure(1, [], has_harmony=False), direct[1]],
                     [direct[0], measure(1, [chord("G")], part="other")]):
            _, matches = scan_progression(bars, degree_pattern([1, 5]))
            self.assertFalse(matches)

    def test_input_accepts_only_numeric_degree_sequences(self):
        for degrees in ([], [1], [1, True], [1, "5"], [1, 8]):
            with self.assertRaises(ValueError):
                degree_pattern(degrees)

    def test_transposed_changes_keep_quality_bass_and_two_different_locations(self):
        def bars(song, steps, start, *, last="minor-seventh", inversion=False, timing=0):
            chords = [chord(steps[0]), chord(steps[1], offset=timing), chord(steps[0]), chord(steps[2], kind=last)]
            if inversion:
                chords[2]["bass"] = {"step": "E" if steps[0] == "C" else "B"}
            return [dict(measure(start+i, [c]), song_id=song) for i, c in enumerate(chords)]
        baseline = bars("a", "CFD", 4, inversion=True)
        targets = (bars("b", "GCA", 10, inversion=True) + bars("c", "GCA", 3) +
                   bars("d", "GCA", 1, last="major") + bars("e", "GCA", 1, inversion=True, timing=4))
        best, coverage = progression_matches(baseline, targets)
        self.assertEqual(coverage, set("bcde"))
        self.assertEqual(sorted(best, key=lambda k: best[k][0], reverse=True), ["b","e","c"])
        _, ref, other = best["b"]
        self.assertEqual([n.symbol for n in other[-1]], ["G", "C", "G/B", "Am7"])
        self.assertEqual((ref[-1][0].label, other[-1][0].label), ("5", "11"))
        self.assertIsNone(progression_matches(baseline, targets, start_bar=6, length=4)[0])
        self.assertEqual(progression_matches(baseline, targets, start_bar=5, length=4)[0], best)
        anchor = {"score_id": "edition", "spans": [{"start": {"bar": 4, "q": 0}}]}
        self.assertEqual(progression_matches(baseline, targets, anchor=anchor)[0], best)
        anchor["spans"][0]["start"]["q"] = 1
        self.assertIsNone(progression_matches(baseline, targets, anchor=anchor)[0])

    def test_cannot_match_across_a_silence_or_by_repeating_two_chords(self):
        seq = [measure(i, [chord(step)]) for i, step in enumerate("CFGC")]
        silence = [*seq[:2], measure(2, [chord(kind="none")]), measure(3, [chord("G")]), measure(4, [chord()])]
        self.assertEqual(progression_matches(seq, silence)[0], {})
        self.assertIsNone(progression_matches([measure(i, [chord(s)]) for i,s in enumerate("CGCGCG")], seq)[0])


if __name__ == "__main__":
    unittest.main()
