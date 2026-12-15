"""seed 데이터 적재: uv run python -m app.seed [--reset]

--reset을 주면 모든 테이블을 지우고 다시 만든다. 주지 않으면 게시글이 이미 있을 때 아무것도 하지 않는다.
게시글은 파일에 적힌 순서대로 넣어 번호(1, 2, …)가 파일 순서를 따른다. 새 글은 파일 끝에 더해야
문서와 예시에 적힌 기존 글 번호가 바뀌지 않는다. 작성 시간은 각 글의 created_at을 그대로 쓴다.
"""

import argparse
import json
from datetime import datetime

from sqlalchemy import func, select

from app import models  # noqa: F401  테이블 정의를 Base.metadata에 등록
from app.config import BACKEND_DIR
from app.db import Base, SessionLocal, create_tables, engine
from app.models import Post
from app.posts import add_comment, create_post
from app.schemas import CommentCreate, PostCreate

SEED_FILE = BACKEND_DIR / "seed" / "posts.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="모든 테이블을 지우고 다시 적재")
    args = parser.parse_args()

    if args.reset:
        Base.metadata.drop_all(engine)
    create_tables()

    raw_posts = json.loads(SEED_FILE.read_text(encoding="utf-8"))

    with SessionLocal() as db:
        if db.scalar(select(func.count(Post.id))):
            print("게시글이 이미 있습니다. 다시 적재하려면 --reset을 주세요.")
            return

        comment_total = 0
        for raw in raw_posts:
            post = create_post(
                db,
                PostCreate.model_validate(raw),
                created_at=datetime.fromisoformat(raw["created_at"]),
            )
            for raw_comment in raw.get("comments", []):
                add_comment(
                    db,
                    post,
                    CommentCreate.model_validate(raw_comment),
                    created_at=datetime.fromisoformat(raw_comment["created_at"]),
                )
                comment_total += 1
        db.commit()

    print(f"게시글 {len(raw_posts)}개, 댓글 {comment_total}개를 적재했습니다.")


if __name__ == "__main__":
    main()
