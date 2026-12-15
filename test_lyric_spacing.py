import unittest

from song_catalog import SongCatalog, normalized_lyric


class LyricSpacingTests(unittest.TestCase):
    def test_hangul_spacing_is_flexible_but_keeps_evidence(self):
        for query in ("아름다운청춘의한장", "아름 다운 청춘의 한장"):
            hit = SongCatalog.lyric_pattern(query).search(normalized_lyric("아름다운 청춘의\n한 장!"))
            self.assertEqual(hit.group(), "아름다운 청춘의 한 장")
        self.assertTrue(SongCatalog.lyric_pattern("두 손에 빔").search("두손에빔"))

    def test_literal_boundaries_and_punctuation(self):
        for query, body in [("안녕", "안녕하세요"), ("밥", "김밥"), ("a b", "ab"),
                            ("a.b", "axb"), ("두손에빔", "두 손에 빔은")]:
            self.assertIsNone(SongCatalog.lyric_pattern(query).search(body))
