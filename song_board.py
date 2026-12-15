"""Publish imported music as board threads and index the persisted posts and comments."""
import hashlib
import json
import re
from datetime import datetime, timezone

from rag import split_text
from song_embeddings import MODEL_ID
from song_sections import split_introduction

REVISION = "music-threads-v3"
NICKNAMES = ("오후네시", "라온별", "귤한조각", "잼토스트", "파란연필", "달빛산책", "소금빵", "우주먼지",
             "레몬소다", "모카한잔", "녹음버튼", "초록물결", "밤공기", "도시고양이", "노을진창가", "주말기타",
             "느린우체통", "별사탕", "구름한점", "바닐라빈", "여름밤", "고래구름", "헤드폰", "호두마루")


def seed_author(key, position):
    # Stable fictional handles, unique within a thread. User authors are never inferred.
    start = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16)
    return NICKNAMES[(start + position * 7) % len(NICKNAMES)]


def prose(block):
    """Section headings determine comment boundaries, not comment titles."""
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"(?m)^#{1,6}[ \t]+.*$", "", block)).strip()


def publish_threads(conn, clean):
    """Refresh managed material only. Never identify a reply by author or title."""
    rows = conn.execute("""SELECT s.*, t.post_id FROM songs s LEFT JOIN song_threads t ON t.song_id=s.id
        WHERE t.song_id IS NULL OR t.revision <> ? || s.import_digest""", (REVISION,)).fetchall()
    for song in rows:
        key = song["id"]
        post = song["post_id"] or hashlib.sha256(("song:" + key).encode()).hexdigest()[:24]
        body, comments = split_introduction(clean(song["description"]), clean(song["summary"]))
        lyrics = json.loads(song["lyrics"])
        title = f"{song['title']} · {song['artist']}"
        tags = ["곡 소개", song["artist"]] + (["가사"] if lyrics else [])
        date = song["modified_at"].replace("Z", "+00:00") or datetime.now(timezone.utc).isoformat()
        values = title, prose(body) or title, seed_author(key, 0), json.dumps(tags, ensure_ascii=False), song["lyrics"]
        if song["post_id"]:
            conn.execute("UPDATE posts SET title=?,body=?,author=?,tags=?,lyrics=? WHERE id=?", (*values, post))
            conn.execute("UPDATE song_threads SET revision=? WHERE song_id=?", (REVISION + song["import_digest"], key))
        else:
            conn.execute("INSERT INTO posts(title,body,author,tags,lyrics,id,created_at) VALUES(?,?,?,?,?,?,?)",
                         (*values, post, date))
            conn.execute("INSERT INTO song_threads(song_id,post_id,revision) VALUES(?,?,?)",
                         (key, post, REVISION + song["import_digest"]))

        existing = {(r["kind"], r["position"]): r["comment_id"] for r in conn.execute(
            """SELECT m.* FROM song_materials m JOIN comments c ON m.comment_id=c.id WHERE c.post_id=?""", (post,))}
        materials = [("description", i, "und", text) for i, text in enumerate(map(prose, comments)) if text]
        for number, (kind, i, language, content) in enumerate(materials, 1):
            author = seed_author(key, number)
            comment = existing.pop((kind, i), None)
            if comment is None:
                comment = conn.execute("INSERT INTO comments(post_id,author,body,created_at) VALUES(?,?,?,?)",
                                       (post, author, content, date)).lastrowid
                conn.execute("INSERT INTO song_materials VALUES(?,?,?,?)", (comment, kind, i, language))
            else:
                conn.execute("UPDATE comments SET body=?,author=? WHERE id=?", (content, author, comment))
                conn.execute("UPDATE song_materials SET language=? WHERE comment_id=?", (language, comment))
        conn.executemany("DELETE FROM comments WHERE id=?", ((i,) for i in existing.values()))
    return len(rows)


def parts(conn, thread):
    yield "post", None, "und", thread["body"]
    for lyric in json.loads(thread["lyrics"]):
        yield "lyrics", None, lyric["language"], lyric["text"]
    replies = conn.execute("""SELECT c.id,c.body,m.kind,m.language FROM comments c
        LEFT JOIN song_materials m ON m.comment_id=c.id WHERE c.post_id=?
        ORDER BY m.position IS NULL, m.position, c.id""", (thread["post_id"],))
    for row in replies:
        yield row["kind"] or "discussion", row["id"], row["language"] or "und", row["body"]


def index_threads(conn, embeddings):
    """Each chunk has a single origin. Cache unchanged vectors when someone replies."""
    threads = conn.execute("""SELECT t.song_id,t.post_id,p.title,p.body,p.lyrics FROM song_threads t
                              JOIN posts p ON p.id=t.post_id WHERE t.dirty>0""").fetchall()
    if not threads:
        return 0
    cache = {}
    for row in conn.execute("""SELECT c.song_id,c.source,c.text,c.embedding FROM song_chunks c
            JOIN song_threads t USING(song_id) WHERE t.dirty=1 AND c.model=?""", (MODEL_ID,)):
        cache[row["song_id"], row["source"], row["text"]] = row["embedding"]
    chunks, pending = [], {}
    for thread in threads:
        key = thread["song_id"]
        positions = {"description": 0, "lyrics": 0}
        for kind, comment_id, language, body in parts(conn, thread):
            source = "lyrics" if kind == "lyrics" else "description"
            sections = re.split(r"\n[^\S\n]*\n+", body.strip()) if source == "lyrics" else [body.strip()]
            for section in sections:
                for text in split_text(section):
                    if not text:
                        continue
                    positions[source] += 1
                    chunks.append((key, source, language, positions[source], text, comment_id, kind))
                    if (key, source, text) not in cache:
                        label = "가사" if source == "lyrics" else "곡 설명"
                        pending[key, source, text] = f"{thread['title']} · {label}\n{text}"
    ordered = sorted(pending, key=lambda k: len(pending[k]))
    for start in range(0, len(ordered), 16):
        batch = ordered[start:start+16]
        vectors = embeddings.embed([pending[k] for k in batch])
        cache.update((k, v.tobytes()) for k, v in zip(batch, vectors))
    conn.execute("DELETE FROM song_chunks WHERE song_id IN (SELECT song_id FROM song_threads WHERE dirty>0)")
    for key, source, language, position, text, comment, kind in chunks:
        chunk = conn.execute("""INSERT INTO song_chunks(song_id,source,language,position,text,model,embedding)
            VALUES(?,?,?,?,?,?,?)""", (key, source, language, position, text, MODEL_ID, cache[key, source, text])).lastrowid
        conn.execute("INSERT INTO song_chunk_refs VALUES(?,?,?)", (chunk, comment, kind))
    conn.execute("UPDATE song_threads SET dirty=0 WHERE dirty>0")
    return len(chunks)
