from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app import posts
from app.db import get_db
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
def create_post(data: PostCreate, db: DB) -> PostDetail:
    post = posts.create_post(db, data)
    db.commit()
    return posts.to_detail(posts.get_post(db, post.id))


@router.post("/{post_id}/comments", status_code=status.HTTP_201_CREATED)
def create_comment(post_id: int, data: CommentCreate, db: DB) -> CommentOut:
    post = posts.get_post(db, post_id)
    if post is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "게시글을 찾을 수 없습니다.")
    comment = posts.add_comment(db, post, data)
    db.commit()
    return CommentOut.model_validate(comment)
