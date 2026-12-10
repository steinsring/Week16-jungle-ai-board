from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Author = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


class CommentCreate(BaseModel):
    author: Author
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    author: str
    body: str
    created_at: datetime


class PostCreate(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
    author: Author
    tags: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, tags: list[str]) -> list[str]:
        cleaned: list[str] = []
        for tag in tags:
            name = tag.strip().lstrip("#")
            if not name:
                continue
            if len(name) > 50:
                raise ValueError(f"태그는 50자 이하여야 합니다: {name[:20]}…")
            if name.lower() not in (t.lower() for t in cleaned):
                cleaned.append(name)
        return cleaned


class PostSummary(BaseModel):
    id: int
    title: str
    author: str
    tags: list[str]
    created_at: datetime
    comment_count: int


class PostDetail(BaseModel):
    id: int
    title: str
    body: str
    author: str
    tags: list[str]
    created_at: datetime
    comments: list[CommentOut]
