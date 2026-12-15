import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

def seed_posts(database):
    catalog = json.loads(Path(__file__).with_name("seed_data.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    added = 0
    with database.connection() as connection:
        for i, entry in enumerate(catalog, start=1):
            created = now - timedelta(days=entry["days_ago"], minutes=i * 7)
            post_id = hashlib.sha256(f"week17-seed:{entry['key']}".encode()).hexdigest()[:24]
            inserted = connection.execute(
                """INSERT INTO posts (id, title, body, author, tags, created_at)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING""",
                (post_id, entry["title"], entry["body"], f"student{i:02d}",
                 json.dumps(entry["tags"], ensure_ascii=False), created.isoformat(timespec="milliseconds")),
            )
            if inserted.rowcount:
                connection.executemany(
                    "INSERT INTO comments (post_id, author, body, created_at) VALUES (?, ?, ?, ?)",
                    ((post_id, f"student{(i + offset) % len(catalog) + 1:02d}", body,
                      (created + timedelta(minutes=offset + 3)).isoformat(timespec="milliseconds"))
                     for offset, body in enumerate(entry["comments"])),
                )
                added += 1
    return added
