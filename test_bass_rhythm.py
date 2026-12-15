import unittest
import zlib
from drum_comparison import onset_vector, shared_onsets


class RhythmEvidenceTests(unittest.TestCase):
    def test_compare_aligned_bars_without_merging_repeated_beats(self):
        a = [{0: 1, 6: 1}, {0: 1, 12: 1}]
        b = [{0: 1, 12: 1}, {0: 1, 6: 1}]
        self.assertEqual(shared_onsets(a, b), (2, 6))
        self.assertEqual(shared_onsets(a, a), (4, 4))

    def test_guitar_chord_attacked_once(self):
        chord = onset_vector({"rhythm_vector": zlib.compress(bytes([3, 100, 0, 0]))})
        note = onset_vector({"rhythm_vector": zlib.compress(bytes([1, 50, 0, 0]))})
        self.assertEqual(shared_onsets([chord], [note]), (1, 1))
