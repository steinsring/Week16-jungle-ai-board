import unittest

from song_sections import split_introduction


class SongSectionsTests(unittest.TestCase):
    def test_intro_and_grouped_instrument_notes(self):
        intro = "## 수록 음반\n\n세 번째 트랙이다."
        parts = "## 파트별 연주\n\n### 드럼\n\n연타를 주의한다.\n\n### 기타\n\n쉰다."
        notes = "## 후렴\n\n같은 선율이 돌아온다."
        body, comments = split_introduction("\n\n".join([intro, parts, notes]), "봄의 노래.")
        self.assertEqual(body, "봄의 노래.\n\n" + intro)
        self.assertEqual(comments, [parts, notes])

    def test_lead_before_heading_and_no_duplicate_summary(self):
        lead = "첫 문장.\n\n두 번째 문장."
        section = "## 곡의 배경\n\n새벽."
        body, comments = split_introduction(lead + "\n\n" + section, "첫 문장. 두 번째 문장.")
        self.assertEqual(body, lead)
        self.assertEqual(comments, [section])

    def test_orphan_heading_stays_with_prose(self):
        text = "## 소개\n\n첫 부분.\n\n## 독창\n\n## 악보\n\n긴 음."
        body, comments = split_introduction(text, "")
        self.assertEqual(comments, ["## 독창\n\n## 악보\n\n긴 음."])
        self.assertEqual("\n\n".join([body, *comments]), text)

    def test_pronunciation_and_link_rows_removed_without_losing_sections_or_credits(self):
        text = ("도입.\n\n[영상](https://example.org/1) · [타브](https://example.org/2)\n"
                "\n## Lyrics\n\n### 한글 발음\n\n읽는 법\n\n## 이후\n\n작곡가 [이름](https://example.org/a)")
        body, comments = split_introduction(text, "")
        self.assertEqual(body, "도입.")
        self.assertEqual(comments, ["## 이후\n\n작곡가 [이름](https://example.org/a)"])
        self.assertEqual(split_introduction("본문\n\n## Lyrics\n### 독일어 발음 (IPA)\n발음", ""), ("본문", []))

    def test_unbroken_long_comment_preserves_all_characters(self):
        body, comments = split_introduction("소개\n\n" + "한" * 7000, "")
        self.assertEqual(body, "소개")
        self.assertTrue(all(0 < len(c) <= 3000 for c in comments))
        self.assertEqual("".join(comments), "한" * 7000)

    def test_short_inputs_and_level_three_headings(self):
        self.assertEqual(split_introduction("", "한줄 소개"), ("한줄 소개", []))
        self.assertEqual(split_introduction("", ""), ("", []))
        self.assertEqual(split_introduction("한 문단", ""), ("한 문단", []))
        self.assertEqual(split_introduction("### A\r\n소개.\r\n\r\n### B\r\n설명.", ""),
                         ("### A\n소개.", ["### B\n설명."]))
