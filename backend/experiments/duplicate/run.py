"""detect_duplicate의 판정 기준을 정하는 실험.

실행: cd backend && uv run python -m experiments.duplicate.run
필요: 개발 DB에 seed와 색인이 되어 있어야 한다. embedding 호출은 초안 수 × 형식 수(22 × 3 = 66건)다.
처음에는 게시글 43개로 기준을 정했고(2026-12-14), seed를 83개로 늘린 뒤 다시 돌려 같은 기준이 맞는지 확인했다.
results.md는 83개로 잰 결과다. 새 글은 초안의 "주제만 같음"·"무관" 주제를 피해서 썼다.

새 글 초안 22개를 세 묶음으로 나눠, 가장 비슷한 기존 글의 유사도(top-1)가 묶음마다 어떻게 갈리는지 본다.
- duplicate: 기존 글과 같은 질문을 다른 말로 쓴 초안. target 글이 1등이어야 한다
- related: 게시판에 같은 주제의 글은 있지만 질문은 다른 초안
- unrelated: 게시판과 무관한 초안

초안을 embedding하는 형식 세 가지도 비교한다. 저장된 chunk는 모두 문서 형식(title: none | text: …)이다.
- document: 초안도 문서 형식으로 (chunk와 같은 모양끼리 비교)
- qa_query: RAG 질문과 같은 형식(task: question answering | query: …)
- search_query: task: search result | query: …
"""

import json
import statistics
from pathlib import Path

from app.db import SessionLocal
from app.embedding import _with_retry, document_input
from app.llm import get_embeddings
from app.mcp_server import draft_document
from app.retriever import retrieve_by_vector

HERE = Path(__file__).resolve().parent
FORMATS = {
    "document": document_input,
    "qa_query": lambda text: f"task: question answering | query: {text}",
    "search_query": lambda text: f"task: search result | query: {text}",
}
GROUPS = {"duplicate": "같은 질문", "related": "주제만 같음", "unrelated": "무관"}


def main() -> None:
    drafts = json.loads((HERE / "drafts.json").read_text(encoding="utf-8"))
    texts = [draft_document(d["title"], d["body"]) for d in drafts]
    model = get_embeddings()

    results: dict[str, list[dict]] = {}
    with SessionLocal() as db:
        for fmt, make_input in FORMATS.items():
            vectors = _with_retry(lambda: model.embed_documents([make_input(t) for t in texts]))
            rows = []
            for draft, vector in zip(drafts, vectors):
                found = retrieve_by_vector(db, vector)
                titles = [p.title for p in found]
                rows.append(
                    {
                        **draft,
                        "top1": found[0].similarity,
                        "top1_title": found[0].title,
                        "second": found[1].similarity if len(found) > 1 else None,
                        "target_rank": titles.index(draft["target"]) + 1 if draft["target"] in titles else None,
                    }
                )
            results[fmt] = rows

    (HERE / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    (HERE / "results.md").write_text(report(results), encoding="utf-8")
    print(report(results))


def report(results: dict[str, list[dict]]) -> str:
    lines = ["# 중복 판정 기준 실험 결과", "", "초안과 가장 비슷한 글의 cosine 유사도(top-1)를 묶음별로 정리했다.", ""]
    lines += ["## 형식별 요약", "", "| 형식 | 같은 질문 min / 중앙값 | 주제만 같음 min / 중앙값 / max | 무관 max | 같은 질문의 target 1등 | 간격(같은 질문 min − 주제만 같음 max) |", "| --- | --- | --- | --- | --- | --- |"]
    for fmt, rows in results.items():
        by = {g: [r["top1"] for r in rows if r["group"] == g] for g in GROUPS}
        dup_rows = [r for r in rows if r["group"] == "duplicate"]
        hit = sum(r["target_rank"] == 1 for r in dup_rows)
        lines.append(
            f"| {fmt} | {min(by['duplicate']):.3f} / {statistics.median(by['duplicate']):.3f} "
            f"| {min(by['related']):.3f} / {statistics.median(by['related']):.3f} / {max(by['related']):.3f} "
            f"| {max(by['unrelated']):.3f} | {hit}/{len(dup_rows)} | {min(by['duplicate']) - max(by['related']):+.3f} |"
        )
    for fmt, rows in results.items():
        lines += ["", f"## {fmt}", "", "| ID | 묶음 | top-1 | 2등 | target 순위 | 1등 글 |", "| --- | --- | --- | --- | --- | --- |"]
        for r in sorted(rows, key=lambda r: -r["top1"]):
            second = f"{r['second']:.3f}" if r["second"] is not None else "-"
            rank = r["target_rank"] if r["target"] else "-"
            lines.append(f"| {r['id']} | {GROUPS[r['group']]} | {r['top1']:.3f} | {second} | {rank} | {r['top1_title']} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
