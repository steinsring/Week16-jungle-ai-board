"""One SQLite connection per Flask application context."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from uuid import uuid4

from flask import Flask, current_app, g

SCHEMA = Path(__file__).resolve().parents[2] / "schema.sql"


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        database = current_app.config["DATABASE"]
        memory = current_app.extensions.get("memory_uri")
        g.db = sqlite3.connect(memory or database, uri=memory is not None)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@contextmanager
def read_guard():
    """Shared-cache memory databases fail immediately on conflicting table locks."""
    if "memory_uri" in current_app.extensions:
        with current_app.extensions["db_write_lock"]:
            yield
    else:
        yield


@contextmanager
def write_transaction():
    """Serialize writes per app and commit or roll back before releasing the lock."""
    with current_app.extensions["db_write_lock"], get_db() as db:
        yield db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app: Flask):
    app.extensions["db_write_lock"] = Lock()
    database = app.config["DATABASE"]
    if database == ":memory:":
        app.extensions["memory_uri"] = f"file:{uuid4().hex}?mode=memory&cache=shared"
    else:
        Path(database).parent.mkdir(parents=True, exist_ok=True)

    app.teardown_appcontext(close_db)
    with app.app_context():
        get_db().executescript(SCHEMA.read_text(encoding="utf-8"))
        if database == ":memory:":
            # Keep this app's in-memory database alive between request connections.
            app.extensions["memory_anchor"] = g.pop("db")
