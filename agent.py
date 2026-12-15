import json
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from rag import source_for
from tools import KST, CONFLICT_SIGNALS


MAX_TOOL_CALLS = 6
INTENTS = {
    "moderation": ("논쟁", "운영자", "신고", "공격적인", "욕설", "싸움"),
    "weekly_report": ("이번 주", "이번주", "주간", "지난 주", "지난주", "많이 나온", "많이 언급"),
    "summary": ("게시글을 요약", "게시글 요약", "댓글 요약", "댓글 흐름", "댓글 정리", "댓글을 요약", "댓글을 정리"),
    "duplicate": ("중복", "올려도", "비슷한 글", "유사", "새 글로"),
    "writing": ("태그", "제목", "글쓰기", "초안", "글 작성"),
}



def classify(request, draft, post_id):
    if draft:
        return "duplicate"
    text = request.casefold()
    for intent, keywords in INTENTS.items():
        if any(keyword in text for keyword in keywords):
            return intent
    if post_id and any(word in text for word in ("요약", "정리")):
        return "summary"
    return "board_qa"


class Run:
    def __init__(self, tools, run_id):
        self.tools = tools
        self.run_id = run_id
        self.seen = set()
        self.steps = []
        self.errors = []

    def call(self, name, **arguments):
        key = (name, json.dumps(arguments, sort_keys=True, ensure_ascii=False))
        if len(self.steps) >= MAX_TOOL_CALLS or key in self.seen:
            reason = "도구 호출 횟수 상한에 도달했어요." if len(self.steps) >= MAX_TOOL_CALLS else "같은 도구와 입력의 반복을 막았어요."
            self.errors.append(f"{name}: {reason}")
            return None
        self.seen.add(key)
        response = self.tools.call(name, arguments, origin="agent", run_id=self.run_id)
        error = response.get("error")
        self.steps.append({"tool": name, "ok": response["ok"], "error": error})
        if error:
            self.errors.append(f"{name}: {error['message']}")
        return response.get("data")


class Agent:
    def __init__(self, tools, database):
        self.tools = tools
        self.database = database

    def run(self, request, post_id=None, draft=None, *, intent=None, keyword="", lookup=False, artist_filter=None, comments_only=False):
        started_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        run = Run(self.tools, uuid4().hex)
        if not post_id:
            match = re.search(r"(?<![0-9a-fA-F])[0-9a-fA-F]{24}(?![0-9a-fA-F])", request)
            post_id = match.group() if match else None
        intent = intent or classify(request, draft, post_id)
        choices = None
        if keyword and not post_id and intent in ("summary", "moderation"):
            found = run.call("search_posts", keyword=keyword, limit=10)
            posts = found["posts"] if found else []
            titles = [p for p in posts if keyword.casefold() in p["title"].casefold()]
            choices = titles or posts
            if len(choices) == 1:
                post_id = choices[0]["id"]
        if choices is not None and not post_id:
            result = {"answer": "확인할 글을 골라 주세요." if choices else "해당 게시글을 찾지 못했어요. 제목을 다시 알려 주세요.",
                      "sources": [source_for(p) for p in choices]}
        elif intent == "duplicate":
            result = self.review_draft(run, draft or {"body": request}, implicit=draft is None)
        elif intent == "writing":
            result = self.help_write(run, request)
        elif intent == "summary":
            result = self.summarize(run, post_id, comments_only)
        elif intent == "moderation":
            result = self.moderate(run, post_id)
        elif intent == "weekly_report":
            result = self.report(run, request)
        elif lookup and post_id:
            post = run.call("get_post", post_id=post_id)
            result = ({"answer": f"네, 〈{post['title']}〉 게시글이 있어요.",
                       "sources": [source_for(post)]} if post else
                      {"answer": "해당 게시글을 확인하지 못했어요.", "sources": []})
        elif lookup and artist_filter:
            found = run.call("search_posts", tag=artist_filter, limit=10)
            matches = found["posts"] if found else []
            result = {"answer": f"〈{artist_filter}〉 태그가 있는 게시글이 {found['total']}개 있어요."
                      if matches else "해당 가수의 게시글을 확인하지 못했어요.",
                      "sources": [source_for(p) for p in matches]}
        else:
            scope = {"post_id": post_id} if post_id else {}
            result = run.call("rag_ask", question=request, **scope) or {
                "answer": "게시판 질문에 대한 답변을 만들지 못했어요.", "sources": [],
            }
        if run.errors:
            result["answer"] += "\n\n도구 오류\n" + "\n".join(run.errors)
        result.update(
            intent=intent, run_id=run.run_id, errors=run.errors, steps=run.steps,
            used_tools=list(dict.fromkeys(step["tool"] for step in run.steps)),
            mode=self.tools.models.mode,
        )
        self.database.record_agent_run({
            "id": run.run_id, "intent": intent, "post_id": post_id,
            "started_at": started_at, "finished_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "steps": run.steps, "errors": run.errors,
            "source_ids": [source["id"] for source in result.get("sources", [])],
        })
        return result

    def review_draft(self, run, draft, *, implicit=False):
        duplicate = run.call("detect_duplicate", **draft)
        sources = duplicate["sources"] if duplicate else []
        linked = [s for s in sources if s.get("song_title")]
        if implicit and linked:
            if len(linked) > 1:
                return {"answer": "관련 곡 소개가 여러 개 있어요. 어느 글과 비교할까요?",
                        "sources": linked, "duplicate_level": "unknown", "needs_draft": True}
            source = linked[0]
            post = run.call("get_post", post_id=source["id"])
            if post:
                count = len(post["comments"])
                return {"answer": f"〈{source['song_title']}〉({source['artist']}) 소개 글이 이미 있어요. [1] "
                                  f"같은 곡을 소개하려는 거라면 기존 글에 댓글을 남기는 걸 추천해요. 현재 댓글은 {count}개예요.\n\n"
                                  "연주 질문이나 커버 후기처럼 다른 내용이라면 새 글로 올려도 좋아요. "
                                  "쓰려는 내용을 알려 주시면 기존 글과 비교해 드릴게요.",
                        "sources": linked, "duplicate_level": "high", "needs_draft": True}
        threads = []
        for source in sources[:2]:
            post = run.call("get_post", post_id=source["id"])
            if post:
                threads.append(post)
        tags = run.call("suggest_tags", **draft)
        proposed = run.call("create_post_draft", **draft)
        level = duplicate["level"] if duplicate else "unknown"
        labels = {"high": "높음", "medium": "검토 필요", "low": "낮음", "unknown": "판단 보류"}
        if linked and level == "medium" and threads:
            advice = (f"「{linked[0]['title']}」 소개 글이 있어요. 같은 곡에 대한 글이어도 질문 내용은 다를 수 있어요. "
                      "기존 댓글에 같은 질문이 있는지 확인하고, 새로운 연주 경험이나 구체적인 질문은 별도 글로 올려도 좋아요.")
        elif level in ("high", "medium") and threads:
            advice = (
                f"「{threads[0]['title']}」의 본문과 댓글을 먼저 확인하고 기존 글에 댓글로 질문해 보세요. "
                "궁금한 조건이나 재현 예시가 다르면 그 차이를 본문에 적고 새 글을 작성해도 좋아요."
            )
        elif level == "low":
            advice = "새 글을 작성해도 좋아요. 이미 이해한 내용과 궁금한 부분을 나눠 적어 보세요."
        else:
            advice = "게시글 상세를 확인한 뒤 새 글이나 기존 글 댓글 중에서 골라 주세요."
        details = [
            {"id": post["id"], "title": post["title"], "comments": len(post["comments"])}
            for post in threads
        ]
        inspected = " · ".join(f"{row['title']} (댓글 {row['comments']}개)" for row in details)
        answer = f"중복 가능성 {labels[level]}\n{advice}"
        if inspected:
            answer += f"\n\n확인한 관련 글\n{inspected}"
        return {
            "answer": answer, "sources": sources, "duplicate_level": level,
            "recommendation": advice, "related_threads": details,
            "recommended_title": proposed["title"] if proposed else "",
            "recommended_tags": tags["tags"] if tags else [],
            "outline": proposed["outline"] if proposed else [],
        }

    def help_write(self, run, request):
        draft = run.call("create_post_draft", body=request)
        return {
            "answer": "초안에 맞춰 제목, 본문 순서와 태그를 제안했어요." if draft else "작성 제안을 만들지 못했어요.",
            "sources": [], "recommended_title": draft["title"] if draft else "",
            "recommended_tags": draft["tags"] if draft else [], "outline": draft["outline"] if draft else [],
        }

    def summarize(self, run, post_id, comments_only=False):
        if not post_id:
            return {"answer": "어느 곡이나 게시글의 댓글을 볼까요? 제목을 알려 주세요." if comments_only
                    else "어느 게시글을 요약할까요? 제목을 알려 주세요.", "sources": []}
        result = run.call("summarize_thread", post_id=post_id, scope="comments" if comments_only else "thread")
        return {
            "answer": result["summary"] if result else "댓글 요약을 만들지 못했어요.",
            "sources": [result["source"]] if result else [],
        }

    def moderate(self, run, post_id):
        if post_id:
            post = run.call("get_post", post_id=post_id)
            if not post:
                return {"answer": "게시글을 확인하지 못했어요.", "sources": []}
            comments = [c for c in post["comments"] if c.get("kind", "discussion") == "discussion"]
            flagged = [(post, c) for c in comments if any(t in c["body"] for t in CONFLICT_SIGNALS)]
            count, hits = len(comments), len(flagged)
            sources = [source_for(post)]
            subject = f"〈{post['title']}〉"
        else:
            result = run.call("search_posts", aggregate="discussion", limit=8)
            if not result:
                return {"answer": "게시판 댓글을 확인하지 못했어요.", "sources": []}
            count, hits = result["discussion_count"], result["flagged_count"]
            flagged = [(row["post"], row) for row in result["flagged"]]
            sources = list({post["id"]: source_for(post) for post, _ in flagged}.values())
            subject = f"게시글 {result['total']}개"
        if not count:
            answer = f"{subject}에 곡 해설과 가사를 제외한 이용자 댓글이 없어 논쟁 여부를 판단하기 어려워요."
        elif hits:
            answer = f"{subject}의 이용자 댓글 {count}개 중 {hits}개에 확인이 필요한 표현이 있어요. 문맥을 확인해 주세요."
            for post, comment in flagged[:8]:
                answer += f"\n• {post['title']} · {comment['author']}: {comment['body'][:130]}"
        else:
            answer = f"{subject}의 이용자 댓글 {count}개에서 설정한 공격적 표현을 찾지 못했어요. 논쟁 여부는 문맥을 확인해 주세요."
        return {"answer": answer, "sources": sources}

    def report(self, run, request):
        today = datetime.now(KST).date()
        start = today - timedelta(days=today.weekday())
        if "지난 주" in request or "지난주" in request:
            start -= timedelta(days=7)
        end = min(today, start + timedelta(days=6))
        recent = run.call("search_posts", date_from=start.isoformat(), date_to=end.isoformat(), aggregate="tags", limit=5)
        if not recent or not recent["posts"]:
            return {"answer": f"{start}부터 {end}까지 집계할 게시글이 없어요.", "sources": []}
        tags = recent["top_tags"]
        ranking = "\n".join(f"• {tag}: {count}개" for tag, count in tags) or "등록된 태그가 없어요."
        total = recent["total"]
        answer = f"{start} ~ {end} · 게시글 전체 {total}개의 태그 집계\n{ranking}"
        return {"answer": answer, "sources": [source_for(post) for post in recent["posts"][:5]]}
