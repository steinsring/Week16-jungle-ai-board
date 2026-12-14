import math

import pytest
from langchain_core.embeddings import Embeddings

from app import embedding, rag
from app.config import settings
from app.db import SessionLocal
from app.models import Chunk, Post
from app.rag import CONTEXT_CHUNKS, INSUFFICIENT_ANSWER, LlmAnswer, generate_answer
from app.retriever import RetrievedChunk, RetrievedPost


class FakeChat:
    """with_structured_output(...).invoke(messages)만 흉내 낸다. 받은 메시지를 기록한다."""

    def __init__(self, reply: LlmAnswer | None = None):
        self.reply = reply
        self.messages = None

    def with_structured_output(self, schema, **kwargs):
        assert schema is LlmAnswer
        return self

    def invoke(self, messages):
        if self.reply is None:
            raise AssertionError("LLM을 부르면 안 되는 경우다")
        self.messages = messages
        return self.reply


def post(post_id: int, title: str, sims: list[float]) -> RetrievedPost:
    chunks = [RetrievedChunk(chunk_id=post_id * 100 + i, seq=i, text=f"{title} 본문{i}", similarity=s) for i, s in enumerate(sims)]
    return RetrievedPost(post_id, title, max(sims), sorted(chunks, key=lambda c: -c.similarity))


def user_message(chat: FakeChat) -> str:
    return chat.messages[-1].content


def test_low_similarity_is_insufficient_without_calling_llm():
    retrieved = [post(1, "먼 글", [settings.rag_min_similarity - 0.01])]

    result = generate_answer("쿠버네티스 질문", retrieved, chat=FakeChat(reply=None))

    assert result.insufficient
    assert result.answer == INSUFFICIENT_ANSWER
    assert result.sources == []
    assert result.retrieved == retrieved


def test_nothing_retrieved_is_insufficient():
    result = generate_answer("질문", [], chat=FakeChat(reply=None))

    assert result.insufficient and result.sources == []


def test_context_has_question_post_ids_titles_and_top_chunks_only():
    retrieved = [post(7, "malloc 정리", [0.80, 0.78, 0.77, 0.60]), post(3, "realloc 질문", [0.79, 0.76, 0.61])]
    chat = FakeChat(LlmAnswer(answer="답 [#7]", insufficient=False, cited_post_ids=[7]))

    generate_answer("malloc 블록 설계는?", retrieved, chat=chat)

    message = user_message(chat)
    assert "malloc 블록 설계는?" in message
    assert "[#7] malloc 정리" in message and "[#3] realloc 질문" in message
    # 유사도 상위 CONTEXT_CHUNKS개 chunk만 들어간다
    assert CONTEXT_CHUNKS == 5
    assert all(f"본문{i}" in message for i in range(2))
    assert "malloc 정리 본문3" not in message and "realloc 질문 본문2" not in message
    # 한 글의 chunk는 글 안의 순서대로 놓인다
    assert message.index("malloc 정리 본문0") < message.index("malloc 정리 본문1") < message.index("malloc 정리 본문2")


def test_sources_are_cited_posts_that_were_in_context():
    retrieved = [post(7, "malloc 정리", [0.8]), post(3, "realloc 질문", [0.7])]
    chat = FakeChat(LlmAnswer(answer="답 [#3]", insufficient=False, cited_post_ids=[3, 999, 3]))

    result = generate_answer("질문", retrieved, chat=chat)

    assert not result.insufficient
    assert result.answer == "답 [#3]"
    assert [(s.post_id, s.title) for s in result.sources] == [(3, "realloc 질문")]  # 없는 999와 중복은 버린다


def test_llm_can_judge_insufficient():
    retrieved = [post(7, "pintos 프로젝트 1 정리", [0.72])]
    chat = FakeChat(LlmAnswer(answer="스왑은 이렇게… [#7]", insufficient=True, cited_post_ids=[7]))

    result = generate_answer("pintos 프로젝트 3 스왑 구현은?", retrieved, chat=chat)

    assert result.insufficient
    assert result.answer == INSUFFICIENT_ANSWER  # 근거 없이 지어낸 답은 보여 주지 않는다
    assert result.sources == []
    assert result.retrieved == retrieved


# ---------- API ----------


def unit(x: float, y: float) -> list[float]:
    n = math.hypot(x, y)
    return [x / n, y / n] + [0.0] * (settings.embedding_dimensions - 2)


class QueryEmbeddings(Embeddings):
    def embed_documents(self, texts):
        raise AssertionError

    def embed_query(self, text):
        return unit(1, 0)


@pytest.fixture
def indexed_post(client, monkeypatch):
    with SessionLocal() as db:
        p = Post(title="DP 점화식", body="작은 문제부터", author="tester")
        db.add(p)
        db.flush()
        db.add(Chunk(post_id=p.id, seq=0, text="작은 문제부터 표를 채운다", embedding=unit(1, 0.2)))
        db.commit()
        post_id = p.id
    monkeypatch.setattr(embedding, "get_embeddings", QueryEmbeddings)
    return post_id


def test_ask_api_returns_answer_sources_and_retrieved(client, indexed_post, monkeypatch):
    chat = FakeChat(LlmAnswer(answer=f"표를 채웁니다 [#{indexed_post}]", insufficient=False, cited_post_ids=[indexed_post]))
    monkeypatch.setattr(rag, "get_chat_model", lambda: chat)

    res = client.post("/api/rag/ask", json={"question": "DP는 어떻게 시작해요?"})

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["answer"] == f"표를 채웁니다 [#{indexed_post}]"
    assert body["insufficient"] is False
    assert body["sources"] == [{"post_id": indexed_post, "title": "DP 점화식"}]
    assert body["retrieved"][0]["post_id"] == indexed_post
    assert body["retrieved"][0]["similarity"] == pytest.approx(1 / math.hypot(1, 0.2))


def test_ask_api_rejects_blank_question(client):
    assert client.post("/api/rag/ask", json={"question": "   "}).status_code == 422


def test_ask_api_returns_502_when_llm_fails(client, indexed_post, monkeypatch):
    class BrokenChat(FakeChat):
        def invoke(self, messages):
            raise RuntimeError("Could not parse response content as the length limit was reached")

    monkeypatch.setattr(rag, "get_chat_model", lambda: BrokenChat())

    res = client.post("/api/rag/ask", json={"question": "DP는 어떻게 시작해요?"})

    assert res.status_code == 502


def test_citations_written_only_in_answer_text_are_used():
    retrieved = [post(7, "malloc 정리", [0.8]), post(3, "realloc 질문", [0.7])]
    chat = FakeChat(LlmAnswer(answer="경계 태그를 씁니다 [#7]. 없는 글 [#42]", insufficient=False, cited_post_ids=[]))

    result = generate_answer("질문", retrieved, chat=chat)

    assert [s.post_id for s in result.sources] == [7]


def test_llm_failure_is_retried_once():
    class FlakyChat(FakeChat):
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("length limit was reached")
            return super().invoke(messages)

    chat = FlakyChat(LlmAnswer(answer="답 [#7]", insufficient=False, cited_post_ids=[7]))

    result = generate_answer("질문", [post(7, "malloc 정리", [0.8])], chat=chat)

    assert chat.calls == 2
    assert result.answer == "답 [#7]"
