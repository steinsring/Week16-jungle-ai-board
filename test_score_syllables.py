import unittest

from score_analysis import lyric_key, lyric_streams, note_position
from score_syllables import syllable_map


def verse(tokens, part="v", bar=2, first=0):
    notes = [{"loc": note_position(part, bar, first + i / 3),
              "end": note_position(part, bar, first + (i + 1) / 3),
              "lyrics": [{"text": token}]} for i, token in enumerate(tokens)]
    return lyric_streams(notes, "vocals")[0]


class SyllableMapTests(unittest.TestCase):
    def test_only_requested_part_and_actual_onsets(self):
        streams = [verse(["봄", "날"], "other"), verse(["한", "박", "자", "쉬어"])]
        self.assertEqual(syllable_map(streams, "v"),
                         {(2, 0): "한", (2, .333333): "박", (2, .666667): "자", (2, 1): "쉬어"})
        self.assertEqual(syllable_map(streams, "unspecified"), {})
        self.assertEqual(syllable_map([], "v", [{"text": "한 박자 쉬어"}]), {})

    def test_raw_text_restores_presentation_not_new_lyrics(self):
        streams = [verse(["오", "늘", "도", "im", "sing", "ing"])]
        result = syllable_map(streams, "v", [{"text": "오늘도\nI'm singing"}])
        self.assertEqual(list(result.values()), ["오", "늘", "도", " I'm", " sing", "ing"])
        unrelated = syllable_map(streams, "v", [{"text": "다른 노래"}])
        self.assertEqual("".join(unrelated.values()), "오늘도imsinging")

    def test_mismatched_word_never_moves_the_next_attack(self):
        stream = verse(list("오늘하늘은맑고바람이분다"))
        raw = [{"text": "오늘 하늘은 흐리고 바람이 분다"}]
        plain = syllable_map([stream], "v")
        result = syllable_map([stream], "v", raw)
        self.assertEqual({k: lyric_key(v) for k, v in result.items()}, plain)
        self.assertEqual(result[(2, round(5 / 3, 6))], "맑")
        self.assertIn(" 분", result.values())

    def test_ambiguous_verse_is_not_chosen_arbitrarily(self):
        streams = [verse(["하", "나"]), verse(["하", "늘"]), verse(["하", "나"]), verse(["끝"], bar=3)]
        self.assertEqual(syllable_map(streams, "v"), {(2, 0): "하", (3, 0): "끝"})

    def test_invalid_offsets_have_no_lyrics(self):
        stream = verse(["음"])
        row = stream["notes"][0]
        stream["notes"] = [(start, end, *row[2:]) for start, end in ((0, 0), (0, 2), (-1, 1))]
        self.assertEqual(syllable_map([stream], "v"), {})


if __name__ == "__main__":
    unittest.main()
