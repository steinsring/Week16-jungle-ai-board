import unittest
from unittest.mock import Mock, MagicMock

from agent import Agent
from tools import BoardTools


class ModeratorTests(unittest.TestCase):
    def setUp(self):
        board, database = Mock(), MagicMock()
        self.tools = BoardTools(board, Mock(mode="local"), Mock(mode="local"), database)
        self.agent = Agent(self.tools, database)
        board.all_threads.return_value = [
            dict(id=str(i), title=f"제목{i}", author="A", tags=["주제", "주제"], created_at="2026-12-13T01:00:00+09:00")
            for i in range(130)]
        self.conn = database.connection.return_value.__enter__.return_value

    def test_all_tags_counted_once_per_post(self):
        result = self.tools.search_posts(limit=5, aggregate="tags")
        self.assertEqual(len(result["posts"]), 5)
        self.assertEqual(result["top_tags"], [("주제", 130)])

    def test_flag_beyond_first_page(self):
        self.conn.execute.return_value = [{"post_id":"129", "body":"닥쳐", "author":"A"}]
        result = self.agent.run("댓글 논쟁 확인", intent="moderation")
        self.assertEqual(result["sources"][0]["id"], "129")

    def test_description_not_discussion(self):
        run = Mock()
        run.call.return_value = dict(id="a", title="곡", comments=[dict(kind="description",body="바보")])
        self.assertIn("이용자 댓글이 없어", self.agent.moderate(run, "a")["answer"])

    def test_invalid_aggregate(self):
        result = self.tools.call("search_posts", {"aggregate":"unknown"}, origin="test")
        self.assertFalse(result["ok"])
