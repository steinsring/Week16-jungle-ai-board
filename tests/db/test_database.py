import sqlite3

import pytest
from flask import Flask

from src.db import get_db, init_app


@pytest.mark.parametrize("memory", [True, False])
def test_each_context_enforces_foreign_keys_and_sees_committed_posts(tmp_path, memory):
    app = Flask(__name__)
    app.config["DATABASE"] = ":memory:" if memory else tmp_path / "data" / "board.db"
    init_app(app)
    with app.app_context():
        first = get_db()
        assert get_db() is first
        with first:
            first.execute("INSERT INTO posts(title, body, author) VALUES ('Q','B','A')")

    with app.app_context():
        with pytest.raises(sqlite3.ProgrammingError):
            first.execute("SELECT 1")
        second = get_db()
        assert second.execute("SELECT title FROM posts").fetchone()["title"] == "Q"
        with pytest.raises(sqlite3.IntegrityError):
            second.execute(
                "INSERT INTO comments(post_id, author, body) VALUES (99, 'A', 'B')"
            )
