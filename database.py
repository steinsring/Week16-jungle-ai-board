import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from dotenv import load_dotenv


PROJECT_DIR = Path(__file__).resolve().parent
SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id TEXT PRIMARY KEY NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    author TEXT NOT NULL,
    tags TEXT NOT NULL,
    created_at TEXT NOT NULL,
    lyrics TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    author TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS comments_by_post ON comments(post_id, id);
CREATE TABLE IF NOT EXISTS rag_index (
    namespace TEXT NOT NULL,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    digest TEXT NOT NULL,
    chunks TEXT NOT NULL,
    indexed_at TEXT NOT NULL,
    PRIMARY KEY (namespace, post_id)
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY,
    tool TEXT,
    origin TEXT NOT NULL,
    argument_names TEXT NOT NULL,
    run_id TEXT,
    started_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    error TEXT
);
CREATE INDEX IF NOT EXISTS tool_calls_by_run ON tool_calls(run_id);
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY NOT NULL,
    intent TEXT NOT NULL,
    post_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    steps TEXT NOT NULL,
    errors TEXT NOT NULL,
    source_ids TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS songs (
    id TEXT PRIMARY KEY NOT NULL,
    title TEXT NOT NULL,
    artist TEXT NOT NULL,
    description TEXT NOT NULL,
    summary TEXT NOT NULL,
    lyrics TEXT NOT NULL,
    modified_at TEXT NOT NULL,
    source_path TEXT NOT NULL,
    import_digest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS song_aliases (
    song_id TEXT NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    alias TEXT NOT NULL,
    PRIMARY KEY(song_id, alias)
);
CREATE TABLE IF NOT EXISTS song_chunks (
    id INTEGER PRIMARY KEY,
    song_id TEXT NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('lyrics', 'description')),
    language TEXT NOT NULL,
    position INTEGER NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    embedding BLOB NOT NULL CHECK (length(embedding) = 1536),
    UNIQUE (song_id, source, position)
);
CREATE TABLE IF NOT EXISTS song_threads (
    song_id TEXT PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    post_id TEXT NOT NULL UNIQUE REFERENCES posts(id) ON DELETE CASCADE,
    revision TEXT NOT NULL,
    dirty INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS song_materials (
    comment_id INTEGER PRIMARY KEY REFERENCES comments(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('description','lyrics')),
    position INTEGER NOT NULL,
    language TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS song_chunk_refs (
    chunk_id INTEGER PRIMARY KEY REFERENCES song_chunks(id) ON DELETE CASCADE,
    comment_id INTEGER REFERENCES comments(id) ON DELETE CASCADE,
    kind TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS refs_by_comment ON song_chunk_refs(comment_id);
CREATE TRIGGER IF NOT EXISTS thread_body_changed AFTER UPDATE OF body,title,tags ON posts BEGIN
    UPDATE song_threads SET dirty=CASE WHEN OLD.title<>NEW.title THEN 2 ELSE max(dirty,1) END WHERE post_id=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS thread_lyrics_changed AFTER UPDATE OF lyrics ON posts BEGIN
    UPDATE song_threads SET dirty=max(dirty,1) WHERE post_id=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS thread_reply_added AFTER INSERT ON comments BEGIN
    UPDATE song_threads SET dirty=max(dirty,1) WHERE post_id=NEW.post_id;
END;
CREATE TRIGGER IF NOT EXISTS thread_reply_changed AFTER UPDATE OF body,post_id ON comments BEGIN
    UPDATE song_threads SET dirty=max(dirty,1) WHERE post_id IN (OLD.post_id,NEW.post_id);
END;
CREATE TRIGGER IF NOT EXISTS thread_reply_deleted AFTER DELETE ON comments BEGIN
    UPDATE song_threads SET dirty=max(dirty,1) WHERE post_id=OLD.post_id;
END;
-- Only mapped, imported material can become a song description or verbatim lyric.
-- Older databases without a thread remain readable until the first sync.
CREATE VIEW IF NOT EXISTS song_documents AS
SELECT s.id, s.title, s.artist, t.post_id,
    CASE WHEN p.id IS NULL THEN s.summary ELSE
        substr(p.body, 1, instr(p.body || char(10), char(10))-1) END AS summary,
    CASE WHEN p.id IS NULL THEN s.description ELSE p.body || coalesce((
        SELECT group_concat(char(10)||char(10)||body, '') FROM (
            SELECT c.body FROM comments c JOIN song_materials m ON m.comment_id=c.id
            WHERE c.post_id=p.id AND m.kind='description' ORDER BY m.position
        )), '') END AS description,
    coalesce(p.lyrics, s.lyrics) AS lyrics
FROM songs s LEFT JOIN song_threads t ON t.song_id=s.id LEFT JOIN posts p ON p.id=t.post_id;
CREATE VIEW IF NOT EXISTS song_passages AS
SELECT c.*, t.post_id, r.comment_id, coalesce(r.kind,c.source) AS kind
FROM song_chunks c LEFT JOIN song_threads t USING(song_id) LEFT JOIN song_chunk_refs r ON r.chunk_id=c.id;
CREATE TABLE IF NOT EXISTS score_models (
    song_id TEXT NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    score_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    model_sha TEXT NOT NULL,
    title TEXT NOT NULL,
    feature_version INTEGER NOT NULL,
    PRIMARY KEY (song_id, score_id)
);
CREATE TABLE IF NOT EXISTS score_parts (
    song_id TEXT NOT NULL,
    score_id TEXT NOT NULL,
    part_id TEXT NOT NULL,
    name TEXT NOT NULL,
    instrument TEXT NOT NULL,
    tab_staves TEXT,
    PRIMARY KEY (song_id, score_id, part_id),
    FOREIGN KEY (song_id, score_id) REFERENCES score_models(song_id, score_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS score_bars (
    song_id TEXT NOT NULL,
    score_id TEXT NOT NULL,
    part_id TEXT NOT NULL,
    bar_index INTEGER NOT NULL,
    bar_id TEXT NOT NULL,
    bar_label TEXT NOT NULL,
    divisions REAL NOT NULL,
    meter_beats REAL NOT NULL,
    meter_beat_type REAL NOT NULL,
    duration REAL NOT NULL,
    harmony_vector BLOB,
    rhythm_vector BLOB NOT NULL,
    pitch_vector BLOB,
    percussion_vector BLOB,
    event_timing BLOB NOT NULL,
    PRIMARY KEY (song_id, score_id, part_id, bar_index),
    FOREIGN KEY (song_id, score_id, part_id)
        REFERENCES score_parts(song_id, score_id, part_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS score_analyses (
    song_id TEXT NOT NULL,
    score_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    metrics TEXT NOT NULL,
    timeline BLOB NOT NULL,
    lyrics BLOB NOT NULL,
    PRIMARY KEY (song_id, score_id),
    FOREIGN KEY (song_id, score_id) REFERENCES score_models(song_id, score_id) ON DELETE CASCADE
);
"""


# Previously, lyrics were managed replies. Move only those replies into the
# original post, preserving the exact text, languages, order and search vectors.
MOVE_POST_LYRICS = """
UPDATE posts AS p SET lyrics=(
    SELECT json_group_array(json_object('language',language,'text',body)) FROM (
        SELECT m.language,c.body FROM comments c JOIN song_materials m ON m.comment_id=c.id
        WHERE c.post_id=p.id AND m.kind='lyrics' ORDER BY m.position
    )
) WHERE p.id IN (SELECT post_id FROM song_threads);
UPDATE song_chunk_refs SET comment_id=NULL WHERE comment_id IN (
    SELECT m.comment_id FROM song_materials m JOIN comments c ON m.comment_id=c.id
    JOIN song_threads t USING(post_id) WHERE m.kind='lyrics'
);
DELETE FROM comments WHERE post_id IN (SELECT post_id FROM song_threads)
    AND id IN (SELECT comment_id FROM song_materials WHERE kind='lyrics');
"""


class Database:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(posts)")}
            if columns and "lyrics" not in columns:
                connection.executescript("""BEGIN IMMEDIATE;
                    ALTER TABLE posts ADD COLUMN lyrics TEXT NOT NULL DEFAULT '[]';
                    DROP VIEW IF EXISTS song_documents;
                """ + SCHEMA + MOVE_POST_LYRICS)
            else:
                connection.executescript(SCHEMA)
            if not any(row["name"] == "tab_staves" for row in connection.execute("PRAGMA table_info(score_parts)")):
                connection.execute("ALTER TABLE score_parts ADD COLUMN tab_staves TEXT")

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as connection, connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection

    def read_index(self, namespace):
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT post_id, digest, chunks FROM rag_index WHERE namespace = ?", (namespace,),
            ).fetchall()
        return {
            row["post_id"]: {"digest": row["digest"], "chunks": json.loads(row["chunks"])}
            for row in rows
        }

    def write_index(self, namespace, entries, indexed_at):
        with self.connection() as connection:
            connection.executemany(
                """INSERT INTO rag_index (namespace, post_id, digest, chunks, indexed_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (namespace, post_id) DO UPDATE SET
                    digest = excluded.digest, chunks = excluded.chunks, indexed_at = excluded.indexed_at
                WHERE excluded.indexed_at >= rag_index.indexed_at""",
                ((namespace, post_id, entry["digest"], json.dumps(entry["chunks"], ensure_ascii=False), indexed_at)
                 for post_id, entry in entries.items()),
            )

    def record_tool_call(self, call):
        with self.connection() as connection:
            connection.execute(
                """INSERT INTO tool_calls (tool, origin, argument_names, run_id, started_at, duration_ms, ok, error)
                VALUES (:tool, :origin, :argument_names, :run_id, :started_at, :duration_ms, :ok, :error)""",
                {**call, "argument_names": json.dumps(call["argument_names"], ensure_ascii=False),
                 "error": json.dumps(call["error"], ensure_ascii=False) if call["error"] else None},
            )

    def record_agent_run(self, run):
        with self.connection() as connection:
            connection.execute(
                """INSERT INTO agent_runs (id, intent, post_id, started_at, finished_at, steps, errors, source_ids)
                VALUES (:id, :intent, :post_id, :started_at, :finished_at, :steps, :errors, :source_ids)""",
                {**run, "steps": json.dumps(run["steps"], ensure_ascii=False),
                 "errors": json.dumps(run["errors"], ensure_ascii=False), "source_ids": json.dumps(run["source_ids"])},
            )


def connect_database():
    load_dotenv(PROJECT_DIR / ".env", override=False)
    path = Path(os.environ.get("SQLITE_PATH") or "week17.sqlite3").expanduser()
    return Database(PROJECT_DIR / path)
