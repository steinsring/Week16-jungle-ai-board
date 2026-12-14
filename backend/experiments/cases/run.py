"""README의 통합 시나리오와 테스트 질문 5개를 실제 서버로 실행하고 원자료를 results.json에 남긴다.

실행: 서버를 띄운 뒤(./dev.sh) cd backend && uv run python -m experiments.cases.run [S T1 …]
사례 ID를 주면 그 사례만 다시 돌려 results.json에서 그 항목만 바꾼다.
LLM과 embedding을 실제로 부른다. 같은 입력이어도 실행마다 결과가 조금씩 다르다.
"""

import json
import sys
import time
import urllib.request
from pathlib import Path

BASE = "http://localhost:8000"
HERE = Path(__file__).resolve().parent
DRAFT = "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다.\n이 질문을 게시판에 올려도 될까요?"
# 작성 화면의 "AI로 점검"이 보내는 요청과 같은 모양(frontend/src/pages/PostNewPage.tsx의 checkWithAi). 제목과 태그는 비웠다
SCENARIO = "\n".join(
    [
        "다음 초안을 게시판에 새 글로 올려도 될지 점검해 줘. 비슷한 글이 이미 있는지, 새 글과 기존 글 댓글 중 무엇이 나을지, 더 나은 제목과 태그를 알려 줘.",
        "",
        "제목: (없음)",
        "태그: (없음)",
        "본문:",
        DRAFT,
    ]
)
CASES = [
    ("S", "agent", {"request": SCENARIO, "request_type": "duplicate_check", "draft": {"title": "", "body": DRAFT}}),
    ("T1", "rag", {"question": "SO_REUSEADDR 옵션은 왜 켜는 건가요?"}),
    ("T2", "rag", {"question": "쿠버네티스에서 HPA 오토스케일링은 어떻게 설정하나요?"}),
    ("T3", "agent", {"request": "프로세스와 스레드 차이를 설명한 글을 찾아줘"}),
    ("T4", "agent", {"request": "논쟁이 심한 댓글이 있는지 봐줘"}),
    ("T5", "agent", {"request": "이번 주 많이 나온 주제를 알려줘"}),
]


def call(kind: str, body: dict):
    path = "/api/rag/ask" if kind == "rag" else "/api/agent/run"
    req = urllib.request.Request(BASE + path, json.dumps(body).encode(), {"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        if kind == "rag":
            return json.load(r)
        return [json.loads(line[6:]) for line in (raw.decode() for raw in r) if line.startswith("data: ")]


def main() -> None:
    only = set(sys.argv[1:])
    path = HERE / "results.json"
    # 일부만 다시 돌리면 나머지 사례의 기존 결과는 남긴다
    out = json.loads(path.read_text(encoding="utf-8")) if only and path.exists() else {}
    for case_id, kind, body in CASES:
        if only and case_id not in only:
            continue
        started = time.perf_counter()
        output = call(kind, body)
        out[case_id] = {"kind": kind, "input": body, "seconds": round(time.perf_counter() - started, 1), "output": output}
        print(case_id, out[case_id]["seconds"], "초")
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
