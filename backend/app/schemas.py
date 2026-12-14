from datetime import datetime
from typing import Annotated, Any, Literal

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


AgentRequestType = Literal[
    "board_question", "duplicate_check", "writing_help", "comment_summary", "moderation", "weekly_report"
]


class AgentDraft(BaseModel):
    """작성 화면의 초안 원문. 중복 판정과 태그 추천 tool에는 LLM이 옮겨 쓴 것 대신 이 원문이 들어간다."""

    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]


class AgentRunRequest(BaseModel):
    request: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    # 목적이 정해진 버튼("AI로 점검", "AI 요약")은 요청에 유형을 담아 보낸다. 있으면 분류를 건너뛴다
    request_type: AgentRequestType | None = None
    draft: AgentDraft | None = None  # "AI로 점검"이 넘긴다


class AgentToolCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tool_name: str
    input: dict[str, Any]
    output: Any | None
    error: str | None
    duration_ms: int | None
    created_at: datetime


class AgentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    request: str
    request_type: str | None
    status: str
    final_answer: str | None
    result: dict[str, Any] | None
    steps: list[dict[str, Any]]
    created_at: datetime
    finished_at: datetime | None
    tool_calls: list[AgentToolCallOut]  # MCP까지 간 호출(tool_calls 테이블)
