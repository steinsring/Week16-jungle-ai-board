import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.embedding import DailyQuotaExceeded
from app.rag import answer_question
from app.schemas import RagAskRequest, RagAskResponse, RagRetrievedPost, RagSource

router = APIRouter(prefix="/api/rag", tags=["rag"])
logger = logging.getLogger(__name__)

DB = Annotated[Session, Depends(get_db)]


@router.post("/ask")
def ask(req: RagAskRequest, db: DB) -> RagAskResponse:
    try:
        result = answer_question(db, req.question)
    except DailyQuotaExceeded as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "오늘 embedding 사용 한도를 다 썼습니다. 내일 다시 시도해 주세요.") from e
    except Exception as e:  # 외부 API(embedding, 채팅 모델) 실패: 시간 초과, 출력 토큰 상한 초과, 네트워크 오류 등
        logger.exception("RAG 답변 생성 실패")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "AI 답변을 만들지 못했습니다. 잠시 뒤 다시 시도해 주세요.") from e
    return RagAskResponse(
        answer=result.answer,
        insufficient=result.insufficient,
        sources=[RagSource(post_id=p.post_id, title=p.title) for p in result.sources],
        retrieved=[RagRetrievedPost(post_id=p.post_id, title=p.title, similarity=p.similarity) for p in result.retrieved],
    )
