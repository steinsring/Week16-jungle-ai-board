from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app import posts
from app.db import get_db
from app.index import reindex_post_in_background
from app.schemas import CommentCreate, CommentOut, PostCreate, PostDetail, PostSummary

router = APIRouter(prefix="/api/posts", tags=["posts"])

DB = Annotated[Session, Depends(get_db)]


@router.get("")
def list_posts(db: DB) -> list[PostSummary]:
    return posts.list_posts(db)


@router.get("/{post_id}")
def get_post(post_id: int, db: DB) -> PostDetail:
    post = posts.get_post(db, post_id)
    if post is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "게시글을 찾을 수 없습니다.")
    return posts.to_detail(post)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_post(data: PostCreate, db: DB, background: BackgroundTasks) -> PostDetail:
    post = posts.create_post(db, data)
    db.commit()
    background.add_task(reindex_post_in_background, post.id)  # 응답을 보낸 뒤 실행된다
    return posts.to_detail(posts.get_post(db, post.id))


@router.post("/{post_id}/comments", status_code=status.HTTP_201_CREATED)
def create_comment(post_id: int, data: CommentCreate, db: DB, background: BackgroundTasks) -> CommentOut:
    post = posts.get_post(db, post_id)
    if post is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "게시글을 찾을 수 없습니다.")
    comment = posts.add_comment(db, post, data)
    db.commit()
    background.add_task(reindex_post_in_background, post_id)  # 댓글도 chunk에 들어가므로 글 전체를 다시 만든다
    return CommentOut.model_validate(comment)
