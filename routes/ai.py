from flask import Blueprint, jsonify, request

from services import agent_service, llm_client, rag_service

ai_bp = Blueprint("ai", __name__, url_prefix="/api")


@ai_bp.post("/rag/ask")
def ask():
    data = request.get_json(silent=True)
    question = data.get("question") if isinstance(data, dict) else None
    if not isinstance(question, str) or not question.strip():
        return jsonify(error="질문을 입력해 주세요."), 400
    try:
        return jsonify(rag_service.ask_rag(question.strip()))
    except llm_client.MissingApiKeyError as error:
        return jsonify(error=str(error)), 503
    except llm_client.LLMServiceError as error:
        return jsonify(error=str(error)), 502
    except Exception:
        # Upstream exception text must not expose API keys or request headers.
        return jsonify(error="검색 또는 AI 응답 처리에 실패했습니다. 잠시 후 다시 시도해 주세요."), 503


@ai_bp.post("/agent/run")
def run_agent():
    try:
        return jsonify(agent_service.run_agent(request.get_json(silent=True)))
    except agent_service.AgentInputError as error:
        return jsonify(error=str(error)), 400
    except llm_client.MissingApiKeyError as error:
        return jsonify(error=str(error)), 503
    except llm_client.LLMServiceError as error:
        return jsonify(error=str(error)), 502
