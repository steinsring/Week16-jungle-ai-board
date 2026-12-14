from src.errors import AppError
from src.providers import get_llm

from ._generation import generate

NO_EVIDENCE = "관련 게시글에서 충분한 근거를 찾지 못했습니다. 상황을 더 자세히 설명하거나 포지션을 첨부해 주세요."


def references(matches):
    return [{k: match[k] for k in ("post_id", "title", "score")} for match in matches]


def rag_answer(question, matches):
    if not matches:
        return NO_EVIDENCE
    if get_llm().offline:
        return "관련 글에서 찾은 내용입니다.\n" + "\n".join(
            m["content"][:400] for m in matches
        )
    result = generate(
        '제공된 관련 글에 근거해 간결하게 답하세요. {"answer":"한국어 답변"}',
        {"question": question, "sources": matches},
    )
    answer = result.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        raise AppError("LLM_ERROR", "답변을 확인할 수 없습니다.", 502)
    return answer


def feedback(post, engine, matches):
    if not engine:
        return {"summary": rag_answer(post["title"] + "\n" + post["body"], matches)}
    if get_llm().offline:
        pv = engine["best_line"]["pv_uci"]
        text = "Stockfish 추천 수는 " + pv[0] + "입니다."
        if engine["played_line"]:
            move = post["played_move_uci"]
            text += (
                " 실제 수가 추천 수와 일치합니다."
                if move == pv[0]
                else f" 실제 수 {move} 이후의 상대 대응도 비교해 보세요."
            )
        return {"summary": text, "recommendation": " → ".join(pv[:5])}
    data = generate(
        "Stockfish 결과에 근거해 초보자에게 설명하세요. 수순에 없는 수를 만들지 말고 실제 수가 없으면 의도를 추측하지 마세요. "
        "첨부한 글의 의견과 엔진 판단을 구분하세요. 각 필드는 문자열입니다. "
        '{"summary":"요약","move_intention":"의도","weakness":"약점","recommendation":"대안","lesson":"다음에 확인할 점"}',
        {
            "title": post["title"],
            "question": post["body"],
            "fen": post["fen"],
            "engine": engine,
            "sources": matches,
        },
    )
    if not isinstance(data.get("summary"), str) or not data["summary"].strip():
        raise AppError("LLM_ERROR", "분석 요약이 없습니다.", 502)
    return {
        k: v
        for k, v in data.items()
        if isinstance(v, str)
        and k in ("summary", "move_intention", "weakness", "recommendation", "lesson")
    }
