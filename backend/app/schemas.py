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


class RagAskRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class RagSource(BaseModel):
    post_id: int
    title: str


class RagRetrievedPost(RagSource):
    similarity: float  # 이 글에서 가장 가까운 chunk의 cosine 유사도


class RagAskResponse(BaseModel):
    answer: str
    insufficient: bool  # 근거 부족이면 true. 이때 sources는 비어 있다
    sources: list[RagSource]  # 답에 실제로 쓴 글
    retrieved: list[RagRetrievedPost]  # 검색된 글 전체
