"""Analyze only the position attached to the user's target post."""

from src.features.coaching import NO_EVIDENCE
from src.errors import AppError
from src.workflows.routing import Call


def analyze_post(session):
    if not session.post_id:
        raise AppError("INVALID_ARGUMENT", "포지션이 첨부된 게시글 번호를 알려 주세요.")

    args = {"post_id": session.post_id}
    summary = session.previous(Call("summarize_thread", args))
    if summary:
        session.answer = summary.text

    lookup = Call("get_post", args)
    previous = session.previous(lookup)
    post = (
        previous.data
        if previous
        else session.execute_one(lookup, keep_answer=bool(summary))
    )
    context = {"post": post}
    if summary and not post["fen"]:
        session.answer += "\n\n이 글에는 포지션이 첨부되지 않아 분석할 수 없습니다."
        session.finish()
        return context

    query = {
        "question": post["title"] + " " + post["body"],
        "exclude_post_id": post["id"],
    }
    related = session.execute_one(Call("rag_search", query), keep_answer=bool(summary))
    context["related"] = related
    if post["fen"]:
        position = {"fen": post["fen"], "played_move_uci": post["played_move_uci"]}
        context["engine"] = session.execute_one(Call("analyze_position", position))
        if summary:
            session.answer = summary.text + "\n\n" + session.answer
    elif not related["matches"]:
        session.answer = NO_EVIDENCE
        session.finish()
        return context
    session.finish(synthesize=True)
    return context
