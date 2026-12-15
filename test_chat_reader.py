import json
import unittest
from unittest.mock import Mock

from chat import chat_turn


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.music = Mock()
        self.music.models.mode = "raon"
        self.music.catalog.mentioned_songs.return_value = []
        self.music.catalog.mentioned_artists.return_value = []
        self.agent = Mock()
        self.agent.run.return_value = {"answer": "요약"}
        self.posts = [{"title": "같은 제목", "id": c * 24} for c in "ab"]

    def ask(self, count=2, **choice):
        self.music.models.generate.return_value = json.dumps({"task": "summary", "operation": "comments", **choice})
        return chat_turn(self.agent, self.music, "이 글 댓글은?", [], self.posts[:count])

    def test_number_retains_selected_duplicate_title(self):
        self.ask(post_number=2, keyword="같은 제목")
        self.assertEqual(self.agent.run.call_args.args[1], self.posts[1]["id"])
        self.assertTrue(self.agent.run.call_args.kwargs["comments_only"])

    def test_single_reference_without_number(self):
        self.ask(1)
        self.assertEqual(self.agent.run.call_args.args[1], self.posts[0]["id"])

    def test_unknown_number_asks_with_exposed_sources(self):
        for number in (None, 0, True, 3):
            self.assertEqual(self.ask(post_number=number)["sources"], self.posts)
        self.agent.run.assert_not_called()

    def test_new_song_overrides_old_post(self):
        self.music.catalog.mentioned_songs.return_value = [{"id": "new", "title": "새 노래"}]
        self.music.catalog.get_song.return_value = {"post_id": "c" * 24, "title": "새 노래"}
        self.ask(post_number=2)
        self.assertEqual(self.agent.run.call_args.args[1], "c" * 24)
