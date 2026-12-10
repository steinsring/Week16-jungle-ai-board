"""LLM 연결 확인: uv run python -m app.check_llm"""

from app.config import settings
from app.llm import get_chat_model, get_embeddings


def main() -> None:
    print(f"채팅 모델: {settings.chat_provider} / {settings.chat_model}")
    reply = get_chat_model().invoke("프로세스와 스레드의 차이를 한 문장으로 설명해 줘.")
    print(f"응답: {reply.text}\n")

    print(f"Embedding 모델: {settings.embedding_provider} / {settings.embedding_model}")
    vector = get_embeddings().embed_query("문맥 교환 비용")
    print(f"벡터 차원: {len(vector)}, 앞 5개 값: {[round(v, 4) for v in vector[:5]]}")


if __name__ == "__main__":
    main()
