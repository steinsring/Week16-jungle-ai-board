"""게시글과 댓글을 다루는 함수들. API 라우터, seed 스크립트, 나중의 MCP tool이 함께 쓴다."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Comment, Post, Tag
from app.schemas import CommentCreate, PostCreate, PostDetail, PostSummary


def _get_or_create_tags(db: Session, names: list[str]) -> list[Tag]:
    if not names:
        return []
    existing = {t.name: t for t in db.scalars(select(Tag).where(Tag.name.in_(names)))}
    tags = []
    for name in names:
        tag = existing.get(name)
        if tag is None:
            tag = Tag(name=name)
            db.add(tag)
        tags.append(tag)
    return tags


def to_detail(post: Post) -> PostDetail:
    return PostDetail(
        id=post.id,
        title=post.title,
        body=post.body,
        author=post.author,
        tags=[t.name for t in post.tags],
        created_at=post.created_at,
        comments=post.comments,
    )


def list_posts(db: Session) -> list[PostSummary]:
    comment_count = (
        select(func.count(Comment.id)).where(Comment.post_id == Post.id).scalar_subquery()
    )
    rows = db.execute(
        select(Post, comment_count)
        .options(selectinload(Post.tags))
        .order_by(Post.created_at.desc(), Post.id.desc())
    )
    return [
        PostSummary(
            id=post.id,
            title=post.title,
            author=post.author,
            tags=[t.name for t in post.tags],
            created_at=post.created_at,
            comment_count=count,
        )
        for post, count in rows
    ]


def get_post(db: Session, post_id: int) -> Post | None:
    return db.scalar(
        select(Post)
        .where(Post.id == post_id)
        .options(selectinload(Post.tags), selectinload(Post.comments))
    )


def create_post(db: Session, data: PostCreate, created_at: datetime | None = None) -> Post:
    post = Post(title=data.title, body=data.body, author=data.author)
    if created_at is not None:
        post.created_at = created_at
    post.tags = _get_or_create_tags(db, data.tags)
    db.add(post)
    db.flush()
    return post


def add_comment(
    db: Session, post: Post, data: CommentCreate, created_at: datetime | None = None
) -> Comment:
    comment = Comment(post=post, author=data.author, body=data.body)
    if created_at is not None:
        comment.created_at = created_at
    db.add(comment)
    db.flush()
    return comment
