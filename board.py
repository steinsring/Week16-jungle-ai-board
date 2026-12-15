import json
from datetime import datetime, timezone
from secrets import token_hex
from artist_names import alias_owner


def serialize_post(row):
    post = {**row, "tags": json.loads(row["tags"])}
    if "lyrics" in post:
        lyrics = json.loads(post.pop("lyrics"))
        if lyrics:
            post["lyrics"] = lyrics
    return post


def serialize_comment(row):
    reply = {field: row[field] for field in ("author", "body", "created_at")}
    if "kind" in row.keys():
        reply.update(id=row["id"], kind=row["kind"] or "discussion")
    return reply


class Board:
    def __init__(self, database):
        self.database = database

    def list_posts(self, query=""):
        artist = alias_owner(query) or ""
        with self.database.connection() as connection:
            rows = connection.execute(
                """SELECT p.id,title,author,tags,created_at,t.song_id,
                       (SELECT count(*) FROM comments WHERE post_id=p.id) AS comment_count
                FROM posts p LEFT JOIN song_threads t ON t.post_id=p.id
                WHERE ?='' OR EXISTS (SELECT 1 FROM songs s WHERE s.id=t.song_id AND s.artist=? AND ?<>'')
                    OR instr(lower(title||' '||author||' '||tags||' '||body),lower(?))
                    OR EXISTS (SELECT 1 FROM json_each(p.lyrics) l
                               WHERE instr(lower(json_extract(l.value,'$.text')),lower(?)))
                    OR EXISTS (SELECT 1 FROM comments c WHERE c.post_id=p.id AND instr(lower(c.body),lower(?)))
                ORDER BY created_at DESC,p.id DESC""", (query, artist, artist, query, query, query)
            )
            return [serialize_post(row) for row in rows]

    def all_threads(self):
        with self.database.connection() as connection:
            connection.execute("BEGIN")
            rows = connection.execute("SELECT * FROM posts ORDER BY created_at DESC, id DESC")
            posts = {row["id"]: {**serialize_post(row), "comments": []} for row in rows}
            for row in connection.execute("SELECT post_id, author, body, created_at FROM comments ORDER BY id"):
                posts[row["post_id"]]["comments"].append(serialize_comment(row))
        return list(posts.values())

    def get_post(self, post_id):
        post_id = post_id.lower()
        with self.database.connection() as connection:
            connection.execute("BEGIN")
            row = connection.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
            if row is None:
                return None
            post = serialize_post(row)
            thread = connection.execute("SELECT song_id FROM song_threads WHERE post_id=?", (post_id,)).fetchone()
            if thread:
                post["song_id"] = thread["song_id"]
                comments = connection.execute("""SELECT c.*,m.kind FROM comments c
                    LEFT JOIN song_materials m ON m.comment_id=c.id WHERE c.post_id=?
                    ORDER BY m.kind IS NULL, m.position, c.id""", (post_id,))
            else:
                comments = connection.execute("SELECT * FROM comments WHERE post_id=? ORDER BY id", (post_id,))
            return {**post, "comments": [serialize_comment(comment) for comment in comments]}

    def create_post(self, title, body, author, tags):
        post = {
            "id": token_hex(12), "title": title, "body": body, "author": author, "tags": tags,
            "comments": [], "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        }
        with self.database.connection() as connection:
            connection.execute(
                """INSERT INTO posts (id, title, body, author, tags, created_at)
                VALUES (:id, :title, :body, :author, :tags, :created_at)""",
                {**post, "tags": json.dumps(tags, ensure_ascii=False)},
            )
        return post

    def add_comment(self, post_id, author, body):
        comment = {
            "author": author, "body": body,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        }
        with self.database.connection() as connection:
            result = connection.execute(
                """INSERT INTO comments (post_id, author, body, created_at)
                SELECT id, :author, :body, :created_at FROM posts WHERE id = :post_id""",
                {**comment, "post_id": post_id.lower()},
            )
        return comment if result.rowcount else None
