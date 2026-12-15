"""RAG 질의응답: 검색한 게시글 chunk를 context로 넣어 LLM이 출처 있는 답을 만든다.

질문 -> retrieve(관련 글 검색) -> "근거 부족" 1차 판정(유사도 임계값) -> context 구성 -> LLM 답변(구조화된 출력)
-> 2차 판정(LLM의 insufficient) -> 인용한 글 ID를 context에 있던 글로 거른다
"""

import logging
import re
from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.llm import get_chat_model
from app.retriever import RetrievedPost, retrieve

logger = logging.getLogger(__name__)

CONTEXT_CHUNKS = 5  # LLM에 넣는 chunk 수. 실험에서 상위 3개로 Evidence 1.000이었고, 여유를 둬 5개(약 1,300자)로 한다

# Raon이 가끔(평가 72회 중 3회) 같은 말을 반복하다 출력 토큰 상한에 걸린다. 다시 부르면 대개 정상으로 답한다.
LLM_ATTEMPTS = 2

INSUFFICIENT_ANSWER = "게시판에서 이 질문에 답할 근거를 찾지 못했습니다. 아직 이 내용을 다룬 게시글이 없는 것 같습니다."

SYSTEM_PROMPT = """너는 크래프톤 정글 학습 게시판의 AI 도우미다. 사용자 메시지에 있는 게시글 발췌(context)만 근거로 질문에 답한다.

규칙:
- context에 있는 내용만 쓴다. 네가 원래 알고 있는 지식으로 보충하거나 추측하지 않는다.
- 답의 각 내용 뒤에 근거가 된 글을 [#글ID] 형식으로 단다.
- context가 질문에 직접 답하지 못하면 insufficient를 true로 한다. 주제만 비슷하고 질문한 내용이 context에 없을 때도 마찬가지다.
- 답했다면(insufficient가 false면) cited_post_ids에 답에 실제로 쓴 글의 ID를 반드시 하나 이상 넣는다.
- 한국어로 간결하게 답한다."""


class LlmAnswer(BaseModel):
    """LLM이 채워 돌려주는 형식(구조화된 출력)."""

    answer: str = Field(description="context만 근거로 쓴 답변. 각 내용 뒤에 [#글ID]로 출처를 단다")
    insufficient: bool = Field(description="context로 질문에 답할 수 없으면 true")
    cited_post_ids: list[int] = Field(description="답변에 실제로 근거로 쓴 글 ID 목록. 답했다면 하나 이상")


@dataclass
class RagResult:
    answer: str
    insufficient: bool
    sources: list[RetrievedPost]  # 답에 실제로 쓴 글(LLM이 인용했고 context에 있던 글)
    retrieved: list[RetrievedPost]  # 검색된 글 전체와 유사도. 근거 부족일 때도 채운다


def answer_question(
    db: Session, question: str, *, chat: BaseChatModel | None = None, embeddings: Embeddings | None = None
) -> RagResult:
    return generate_answer(question, retrieve(db, question, embeddings=embeddings), chat=chat)


def generate_answer(question: str, retrieved: list[RetrievedPost], *, chat: BaseChatModel | None = None) -> RagResult:
    # 1차 판정: 가장 가까운 chunk도 멀면 확실히 무관한 질문이다. LLM을 부르지 않는다.
    if not retrieved or retrieved[0].similarity < settings.rag_min_similarity:
        return RagResult(INSUFFICIENT_ANSWER, True, [], retrieved)

    context = select_context(retrieved, CONTEXT_CHUNKS)
    model = (chat or get_chat_model()).with_structured_output(LlmAnswer)
    reply = _invoke_with_retry(model, [SystemMessage(SYSTEM_PROMPT), HumanMessage(build_user_message(question, context))])

    # 2차 판정: 주제는 같지만 답이 없는 경우는 LLM만 알아본다. 이때 쓴 답은 근거가 없으므로 보여 주지 않는다.
    if reply.insufficient:
        return RagResult(INSUFFICIENT_ANSWER, True, [], retrieved)

    # 모델이 본문에는 [#ID]를 달고 cited_post_ids를 비워 두기도 해서 둘을 합친다.
    cited_ids = reply.cited_post_ids + [int(i) for i in re.findall(r"\[#(\d+)\]", reply.answer)]
    in_context = {p.post_id: p for p in context}
    cited = [in_context[i] for i in dict.fromkeys(cited_ids) if i in in_context]  # 지어낸 ID와 중복은 버린다
    return RagResult(reply.answer, False, cited, retrieved)


def _invoke_with_retry(model, messages) -> LlmAnswer:
    for attempt in range(1, LLM_ATTEMPTS + 1):
        try:
            return model.invoke(messages)
        except Exception:
            if attempt == LLM_ATTEMPTS:
                raise
            logger.warning("RAG 답변 생성 실패, 다시 시도합니다 (%d/%d)", attempt, LLM_ATTEMPTS, exc_info=True)
    raise AssertionError("도달하지 않는다")


def select_context(retrieved: list[RetrievedPost], n_chunks: int) -> list[RetrievedPost]:
    """유사도 상위 n_chunks개 chunk만 남긴다. 글 순서는 유지하고, 한 글의 chunk는 글 안의 순서(seq)로 놓는다."""
    chosen = sorted((c for p in retrieved for c in p.chunks), key=lambda c: -c.similarity)[:n_chunks]
    chosen_ids = {c.chunk_id for c in chosen}
    context = []
    for p in retrieved:
        chunks = sorted((c for c in p.chunks if c.chunk_id in chosen_ids), key=lambda c: c.seq)
        if chunks:
            context.append(RetrievedPost(p.post_id, p.title, p.similarity, chunks))
    return context


def build_user_message(question: str, context: list[RetrievedPost]) -> str:
    blocks = [f"[#{p.post_id}] {p.title}\n" + "\n...\n".join(c.text for c in p.chunks) for p in context]
    return "context:\n\n" + "\n\n".join(blocks) + f"\n\n질문: {question}"
