"""RAG 답변의 "근거 부족" 판정 평가.

실행: cd backend && uv run python -m experiments.rag_answer.run
필요: 개발 DB에 seed와 색인(uv run python -m app.index)이 되어 있어야 한다.
results.md는 게시글 43개일 때(2026-12-12) 잰 결과다. 2026-12-14에 seed를 83개로 늘렸고, 새 글은 이 실험의
"답이 없는 질문" 주제(argument passing, 버퍼 캐시, HTTPS, B-트리, 이력서 등)를 피해서 썼다.

운영 코드(app.rag)를 그대로 돌린다. 질문 하나당 검색(embedding 1건)은 한 번, 답변 생성(Raon)은 RUNS번 한다.
Raon은 temperature가 1.0으로 고정이라 같은 질문에도 판단이 흔들릴 수 있어서 여러 번 잰다.

- 답이 있는 질문: chunking 실험 질문에서 유형별로 고른 10개. 근거 부족이라고 하지 않고 정답 글을 인용해야 성공.
- 답이 없는 질문: chunking 실험의 다른 분야 질문 4개 + questions.json 10개
  (다른 분야 5개, 주제는 게시판과 같지만 답이 게시판에 없는 질문 5개). 근거 부족이라고 해야 성공.
"""

import json
from pathlib import Path

from app.config import settings
from app.db import SessionLocal
from app.embedding import embed_query
from app.rag import generate_answer
from app.retriever import retrieve_by_vector

HERE = Path(__file__).resolve().parent
RUNS = 3
ANSWERABLE = ["P01", "C03", "C09", "L05", "L10", "L15", "H07", "H11", "H12", "H16"]
OFF_TOPIC_FROM_CHUNKING = ["N01", "N02", "N03", "N04"]
TYPE_NAMES = {"answerable": "답이 있음", "off_topic": "다른 분야", "near_topic": "주제는 같고 답이 없음"}


def load_questions() -> list[dict]:
    chunking = {q["id"]: q for q in json.loads((HERE.parent / "chunking" / "queries.json").read_text(encoding="utf-8"))}
    questions = [{**chunking[i], "type": "answerable"} for i in ANSWERABLE]
    questions += [{**chunking[i], "type": "off_topic"} for i in OFF_TOPIC_FROM_CHUNKING]
    questions += [{**q, "relevant": []} for q in json.loads((HERE / "questions.json").read_text(encoding="utf-8"))]
    return questions


def main() -> None:
    questions = load_questions()
    rows = []
    with SessionLocal() as db:
        for q in questions:
            retrieved = retrieve_by_vector(db, embed_query(q["query"]))
            runs = []
            for _ in range(RUNS):
                try:
                    result = generate_answer(q["query"], retrieved)
                except Exception as e:  # 출력 토큰 상한, 시간 초과 등. 실패한 실행으로 센다
                    runs.append({"insufficient": False, "stage": "error", "cited": [], "hit": False, "answer": f"오류: {type(e).__name__}: {str(e)[:200]}"})
                    continue
                stage = "threshold" if result.insufficient and retrieved[0].similarity < settings.rag_min_similarity else "llm"
                cited_titles = [s.title for s in result.sources]
                runs.append(
                    {
                        "insufficient": result.insufficient,
                        "stage": stage,
                        "cited": cited_titles,
                        "hit": bool(set(cited_titles) & set(q["relevant"])),
                        "answer": result.answer,
                    }
                )
                if stage == "threshold":
                    break  # 임계값 판정은 LLM을 부르지 않아 매번 같다
            ok = [r["stage"] != "error" and ((not r["insufficient"] and r["hit"]) if q["relevant"] else r["insufficient"]) for r in runs]
            rows.append({**q, "top1": retrieved[0].similarity, "runs": runs, "ok": ok})
            print(f"{q['id']} {q['type']:<10} top1 {retrieved[0].similarity:.3f}  성공 {sum(ok)}/{len(ok)}  {runs[0]['stage']}")
    write_report(rows)


def write_report(rows: list[dict]) -> None:
    lines = [
        "# RAG \"근거 부족\" 판정 평가",
        "",
        "`uv run python -m experiments.rag_answer.run`이 만든 파일입니다. 손으로 고치지 마세요.",
        "",
        f"- 운영 코드(`app.rag`)를 그대로 돌렸습니다. 임계값 `RAG_MIN_SIMILARITY` = {settings.rag_min_similarity:.2f}, 채팅 모델은 `.env`의 모델입니다.",
        f"- 질문마다 검색은 한 번, 답변 생성은 {RUNS}번 했습니다(Raon은 temperature 1.0 고정). 임계값에서 걸린 질문은 LLM을 부르지 않으므로 한 번만 셉니다.",
        "- 성공 기준: 답이 있는 질문은 근거 부족이라고 하지 않고 정답 글을 인용해야 합니다. 답이 없는 질문은 근거 부족이라고 해야 합니다.",
        "",
        "## 유형별",
        "",
        "| 유형 | 질문 수 | 성공률 | 임계값에서 걸림 | LLM이 근거 부족 판정 | 오류 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for t, name in TYPE_NAMES.items():
        group = [r for r in rows if r["type"] == t]
        all_runs = [run for r in group for run in r["runs"]]
        oks = [o for r in group for o in r["ok"]]
        by_threshold = sum(r["runs"][0]["stage"] == "threshold" for r in group)
        by_llm = sum(run["insufficient"] and run["stage"] == "llm" for run in all_runs)
        llm_runs = sum(run["stage"] == "llm" for run in all_runs)
        errors = sum(run["stage"] == "error" for run in all_runs)
        lines.append(f"| {name} | {len(group)} | {sum(oks)}/{len(oks)} | {by_threshold}/{len(group)} 질문 | {by_llm}/{llm_runs} 회 | {errors} 회 |")
    lines += [
        "",
        "## 질문별",
        "",
        "| ID | 유형 | 질문 | 1등 유사도 | 성공 | 판정 | 인용한 글 (첫 번째 실행) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        stage = "임계값" if r["runs"][0]["stage"] == "threshold" else "LLM"
        cited = ", ".join(r["runs"][0]["cited"]) or "-"
        lines.append(
            f"| {r['id']} | {TYPE_NAMES[r['type']]} | {r['query'][:40]} | {r['top1']:.3f} | {sum(r['ok'])}/{len(r['ok'])} | {stage} | {cited[:60]} |"
        )
    failures = [(r, run) for r in rows for ok, run in zip(r["ok"], r["runs"]) if not ok]
    lines += ["", "## 실패한 실행의 답변", ""]
    if not failures:
        lines.append("없음")
    for r, run in failures:
        verdict = "오류" if run["stage"] == "error" else "근거 부족" if run["insufficient"] else "답변"
        lines += [f"**{r['id']}** {r['query']} → {verdict}, 인용: {', '.join(run['cited']) or '-'}", "", "> " + run["answer"].replace("\n", "\n> "), ""]
    (HERE / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"결과: {HERE / 'results.md'}")


if __name__ == "__main__":
    main()
