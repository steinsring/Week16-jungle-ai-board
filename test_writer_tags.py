import unittest
from unittest.mock import Mock, patch

from tools import BoardTools


class WriterTagsTest(unittest.TestCase):
    def setUp(self):
        self.tools = BoardTools(Mock(), Mock(), Mock(), Mock())
        self.tools.models.generate.return_value = None

    @patch("song_catalog.SongCatalog.list_songs")
    def test_artist_only_request_preserves_name_and_no_invented_song(self, songs):
        songs.return_value = [{"title": "예뻤어", "artist": "DAY6", "id": "s"}]
        body = "데이식스 합주곡 추천받고 싶어요"
        self.assertEqual(self.tools.suggest_tags(body)["tags"], ["DAY6"])
        self.assertEqual(self.tools.create_post_draft(body)["tags"], ["DAY6"])
        self.assertEqual(self.tools.models.generate.call_args.args[1]["tags"], ["DAY6"])

    @patch("song_catalog.SongCatalog.list_songs", return_value=[])
    def test_instrument_tags_work_without_a_catalog_title(self, songs):
        draft = self.tools.create_post_draft("기타 솔로를 연습할 때 오른손 피킹이 꼬이는 문제")
        self.assertEqual(draft["tags"], ["기타"])
        self.assertNotIn("베이스", self.tools.suggest_tags("데이터베이스 인덱스")["tags"])
