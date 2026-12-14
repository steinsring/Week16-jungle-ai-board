"""chunking 전략 비교 실험.

실행: cd backend && uv run python -m experiments.chunking.run [--cached-only]

seed/posts.json의 게시글을 전략마다 다르게 chunk로 나누고, queries.json의 질문으로 검색해서
게시글 단위 Recall@3, Recall@5, MRR과 chunk 단위 Evidence@3, 문맥 길이@3을 잰다. 결과는 results.md에 쓴다.

- 검색은 운영과 같은 방식이다: 질문 벡터와 모든 chunk 벡터의 cosine 유사도로 정렬(exact scan).
- chunk 경계가 전략마다 달라서, 검색된 chunk를 게시글로 바꾼 뒤(처음 나온 순서) 채점한다.
- embedding 결과는 .cache/에 저장해 다시 실행할 때 API를 부르지 않는다.
- Gemini 무료 등급은 모델마다 하루 embedding 1000건이 한도다. 한도에 걸리면 끝난 전략까지만 보고서를 쓴다.
  --cached-only를 주면 API를 부르지 않고 캐시에 있는 질문과 전략만 평가한다.
"""

import argparse
import hashlib
import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import tiktoken
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import BACKEND_DIR, settings
from app.llm import get_embeddings

HERE = Path(__file__).resolve().parent
CACHE_FILE = HERE / ".cache" / "embeddings.npz"
RESULTS_FILE = HERE / "results.md"
SEED_FILE = BACKEND_DIR / "seed" / "posts.json"

CHUNK_SIZE, CHUNK_OVERLAP = 500, 100  # S3, S4b, S5
FIXED_SIZE, FIXED_OVERLAP = 300, 50  # S2
TOKEN_SIZE, TOKEN_OVERLAP = 160, 28  # S6. o200k 기준 한국어 약 1.85자/토큰이라 S2와 비슷한 길이
SEMANTIC_PERCENTILE = 95  # S4. LangChain SemanticChunker 기본값
MIN_PIECE = 80  # S4b에서 너무 작은 조각을 만들지 않는 하한


# ---------- 데이터 ----------


@dataclass
class Post:
    id: int
    title: str
    tags: list[str]
    body: str
    comments: list[str]


@dataclass
class Chunk:
    post_id: int
    kind: str  # whole | window | post | comments
    title: str | None  # embedding 문서 형식의 title 칸. 헤더를 쓰지 않으면 None
    text: str


# 실험은 게시글 43개로 했다(2026-12-12). 2026-12-14에 seed를 83개로 늘렸지만, queries.json의 정답 글은
# 43개 기준으로 매겼으므로 다시 돌릴 때도 앞의 43개만 쓴다. seed는 파일 순서대로 적재해서 앞 43개의 번호는 그대로다.
EXPERIMENT_POSTS = 43


def load_posts() -> list[Post]:
    raw = json.loads(SEED_FILE.read_text(encoding="utf-8"))[:EXPERIMENT_POSTS]
    # seed.py와 같은 순서로 적재하므로 DB id와 같다
    return [
        Post(i, p["title"], p["tags"], p["body"], [c["body"] for c in p["comments"]])
        for i, p in enumerate(raw, start=1)
    ]


def tags_line(post: Post) -> str:
    return "태그: " + ", ".join(post.tags)


def comments_text(post: Post) -> str:
    return "\n".join(f"- {c}" for c in post.comments)


def full_text(post: Post) -> str:
    return f"제목: {post.title}\n{tags_line(post)}\n\n{post.body}\n\n댓글:\n{comments_text(post)}"


# ---------- embedding (캐시 포함) ----------


class QuotaExhausted(Exception):
    """하루 한도를 다 썼다. 기다려도 소용없으니 바로 멈춘다."""


class CacheMiss(Exception):
    """--cached-only인데 캐시에 없는 텍스트가 있다."""


class Embedder:
    """gemini-embedding-2는 task_type 대신 입력 앞에 작업 지시를 붙이는 방식을 권장한다."""

    def __init__(self, cached_only: bool = False) -> None:
        self.cached_only = cached_only
        self.model = get_embeddings()
        self.model_name = settings.embedding_model
        self.dim = settings.embedding_dimensions
        self.calls = 0  # 이번 실행에서 실제 API로 보낸 텍스트 수 (캐시 제외)
        self.sentence_requests = 0  # 의미 단위 분할에 쓴 문장 embedding 수 (캐시 포함)
        self.cache: dict[str, np.ndarray] = {}
        if CACHE_FILE.exists():
            data = np.load(CACHE_FILE)
            self.cache = {k: data[k] for k in data.files}

    def save(self) -> None:
        CACHE_FILE.parent.mkdir(exist_ok=True)
        np.savez(CACHE_FILE, **self.cache)

    def _key(self, kind: str, text: str) -> str:
        return hashlib.sha1(f"{self.model_name}|{self.dim}|{kind}|{text}".encode()).hexdigest()

    def _embed(self, kind: str, texts: list[str]) -> np.ndarray:
        missing = list(dict.fromkeys(t for t in texts if self._key(kind, t) not in self.cache))
        if missing and self.cached_only:
            raise CacheMiss(f"{kind} {len(missing)}개")
        for start in range(0, len(missing), 20):
            batch = missing[start : start + 20]
            for attempt in range(40):
                try:
                    if kind == "query":
                        vectors = [self.model.embed_query(t) for t in batch]
                    else:
                        vectors = self.model.embed_documents(batch)
                    break
                except Exception as e:
                    if "PerDay" in str(e) or "per day" in str(e):
                        raise QuotaExhausted(str(e)[:200]) from e
                    wait = 65  # 분당 한도(429)는 1분 기다리면 풀린다
                    detail = str(e) if attempt == 0 else str(e)[:120]
                    print(f"  embedding 실패({len(batch)}개), {wait}초 뒤 재시도: {detail}")
                    time.sleep(wait)
            else:
                raise RuntimeError("embedding을 계속 실패했습니다")
            for t, v in zip(batch, vectors):
                self.cache[self._key(kind, t)] = np.asarray(v, dtype=np.float32)
            self.calls += len(batch)
            self.save()
        matrix = np.stack([self.cache[self._key(kind, t)] for t in texts])
        return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)  # cosine을 내적으로 계산하려고 정규화

    def documents(self, chunks: list[Chunk], prefix: bool = True) -> np.ndarray:
        if prefix:
            texts = [f"title: {c.title or 'none'} | text: {c.text}" for c in chunks]
        else:
            texts = [c.text if c.title is None else f"{c.title}\n{c.text}" for c in chunks]
        return self._embed("doc", texts)

    def query_text(self, query: str, prefix: bool = True) -> str:
        return f"task: question answering | query: {query}" if prefix else query

    def has_query(self, query: str, prefix: bool = True) -> bool:
        return self._key("query", self.query_text(query, prefix)) in self.cache

    def queries(self, queries: list[str], prefix: bool = True) -> np.ndarray:
        return self._embed("query", [self.query_text(q, prefix) for q in queries])

    def sentences(self, sentences: list[str]) -> np.ndarray:
        # 이웃 문장끼리 비교하는 대칭 작업이라 같은 형식을 양쪽에 쓴다
        self.sentence_requests += len(sentences)
        return self._embed("sentence", [f"task: sentence similarity | query: {s}" for s in sentences])


# ---------- 자르는 방법 ----------


def fixed_windows(text: str, size: int, overlap: int) -> list[str]:
    step = size - overlap
    return [text[i : i + size] for i in range(0, max(len(text) - overlap, 1), step)]


ENC = tiktoken.get_encoding("o200k_base")


def token_windows(text: str, size: int, overlap: int) -> list[str]:
    tokens = ENC.encode(text)
    step = size - overlap
    # 창 경계가 한글 글자의 바이트 중간에 걸리면 그 조각만 버린다
    return [
        ENC.decode_bytes(tokens[i : i + size]).decode("utf-8", errors="ignore")
        for i in range(0, max(len(tokens) - overlap, 1), step)
    ]


RECURSIVE = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP,
    separators=["\n\n", "\n", ". ", "? ", "! ", ", ", " ", ""],
    keep_separator="end",
)

SENTENCE_RE = re.compile(r"(?<=[.?!])\s+|\n+")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_RE.split(text) if s.strip()]


def neighbor_distances(sentences: list[str], embedder: Embedder) -> np.ndarray:
    """LangChain SemanticChunker와 같은 방식: 각 문장을 앞뒤 1문장과 묶어 embedding하고 이웃끼리의 cosine 거리를 잰다."""
    combined = [" ".join(sentences[max(0, i - 1) : i + 2]) for i in range(len(sentences))]
    vectors = embedder.sentences(combined)
    return 1 - np.sum(vectors[:-1] * vectors[1:], axis=1)  # distances[i]: 문장 i와 i+1 사이


def join_groups(sentences: list[str], cuts: list[int]) -> list[str]:
    pieces, start = [], 0
    for cut in sorted(cuts):  # cut i: 문장 i 뒤에서 자른다
        pieces.append(" ".join(sentences[start : cut + 1]))
        start = cut + 1
    pieces.append(" ".join(sentences[start:]))
    return pieces


def semantic_percentile(text: str, embedder: Embedder) -> list[str]:
    sentences = split_sentences(text)
    if len(sentences) < 2:
        return [text]
    distances = neighbor_distances(sentences, embedder)
    threshold = np.percentile(distances, SEMANTIC_PERCENTILE)
    return join_groups(sentences, [i for i, d in enumerate(distances) if d > threshold])


def semantic_capped(text: str, embedder: Embedder) -> list[str]:
    """의미 경계 + 길이 상한: 500자를 넘는 부분만, 거리가 큰 경계부터 잘라 모든 조각이 500자 이하가 되게 한다."""
    if len(text) <= CHUNK_SIZE:
        return [text]
    sentences = split_sentences(text)
    if len(sentences) < 2:
        return RECURSIVE.split_text(text)
    distances = neighbor_distances(sentences, embedder)
    cuts: list[int] = []
    for i in np.argsort(-distances):
        pieces = join_groups(sentences, cuts)
        if all(len(p) <= CHUNK_SIZE for p in pieces):
            break
        candidate = join_groups(sentences, cuts + [int(i)])
        if min(len(p) for p in candidate) >= MIN_PIECE:
            cuts.append(int(i))
    # 문장 하나가 500자를 넘는 경우만 재귀 분할로 마무리
    return [s for p in join_groups(sentences, cuts) for s in (RECURSIVE.split_text(p) if len(p) > CHUNK_SIZE else [p])]


# ---------- 전략 ----------

Splitter = Callable[[str], list[str]]


def structured(posts: list[Post], split: Splitter, header: bool) -> list[Chunk]:
    """본문 chunk와 댓글 묶음 chunk를 따로 만든다. header면 제목은 title 칸에, 태그는 본문 앞에 붙인다."""
    chunks = []
    for p in posts:
        for kind, section in (("post", p.body), ("comments", comments_text(p))):
            for piece in split(section):
                if header:
                    label = "\n댓글:\n" if kind == "comments" else "\n"
                    chunks.append(Chunk(p.id, kind, p.title, f"{tags_line(p)}{label}{piece}"))
                else:
                    chunks.append(Chunk(p.id, kind, None, piece))
    return chunks


def s1_whole(posts, _):
    return [Chunk(p.id, "whole", p.title, f"{tags_line(p)}\n{p.body}\n\n댓글:\n{comments_text(p)}") for p in posts]


def s2_fixed_chars(posts, _):
    return [Chunk(p.id, "window", None, w) for p in posts for w in fixed_windows(full_text(p), FIXED_SIZE, FIXED_OVERLAP)]


def s6_fixed_tokens(posts, _):
    return [Chunk(p.id, "window", None, w) for p in posts for w in token_windows(full_text(p), TOKEN_SIZE, TOKEN_OVERLAP)]


def s3_recursive(posts, _):
    return structured(posts, RECURSIVE.split_text, header=True)


def s4_semantic(posts, embedder):
    return structured(posts, lambda t: semantic_percentile(t, embedder), header=True)


def s4b_semantic_capped(posts, embedder):
    return structured(posts, lambda t: semantic_capped(t, embedder), header=True)


def s5_no_header(posts, _):
    return structured(posts, RECURSIVE.split_text, header=False)


STRATEGIES = [
    # (이름, 설명, chunk 함수, 작업 지시 prefix 사용)
    ("S1", "통째로 (글 하나 = chunk 하나)", s1_whole, True),
    ("S2", "고정 길이 300자 (overlap 50)", s2_fixed_chars, True),
    ("S6", f"고정 길이 {TOKEN_SIZE}토큰 (overlap {TOKEN_OVERLAP}, o200k)", s6_fixed_tokens, True),
    ("S3", "본문/댓글 분리 + 재귀 500자 (overlap 100) + 헤더", s3_recursive, True),
    ("S4", "본문/댓글 분리 + 의미 단위 (percentile 95) + 헤더", s4_semantic, True),
    ("S4b", "본문/댓글 분리 + 의미 단위 + 500자 상한 + 헤더", s4b_semantic_capped, True),
    ("S5", "S3에서 헤더만 뺌", s5_no_header, True),
    ("S3-np", "S3에서 작업 지시 prefix만 뺌", s3_recursive, False),
]


# ---------- 평가 ----------


def rank_posts(scores: np.ndarray, chunks: list[Chunk]) -> tuple[list[int], list[float]]:
    """chunk 점수 순서대로 게시글을 처음 나온 순서로 모은다. 게시글 점수는 그 글의 최고 chunk 점수."""
    order, best, seen = [], [], set()
    for i in np.argsort(-scores):
        pid = chunks[i].post_id
        if pid not in seen:
            seen.add(pid)
            order.append(pid)
            best.append(float(scores[i]))
    return order, best


def evaluate(chunks, doc_vecs, query_vecs, queries, title_to_id):
    per_query = []
    for q, qv in zip(queries, query_vecs):
        scores = doc_vecs @ qv
        order, best = rank_posts(scores, chunks)
        relevant = {title_to_id[t] for t in q["relevant"]}
        row = {"id": q["id"], "type": q["type"], "top1": best[0], "top5": order[:5]}
        # chunk 단위: LLM에 context로 들어갈 상위 3개 chunk에 실제 근거 문장이 있는가, 그리고 그 길이
        top3 = [chunks[i] for i in np.argsort(-scores)[:3]]
        row["ctx3"] = sum(len(c.text) + len(c.title or "") for c in top3)
        if relevant:
            row["ev3"] = float(any(c.post_id in relevant and any(e in c.text for e in q["evidence"]) for c in top3))
            row["r3"] = len(relevant & set(order[:3])) / len(relevant)
            row["r5"] = len(relevant & set(order[:5])) / len(relevant)
            first = next(rank for rank, pid in enumerate(order, 1) if pid in relevant)
            row["rr"] = 1 / first
            row["first_rank"] = first
        per_query.append(row)
    return per_query


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cached-only", action="store_true", help="API를 부르지 않고 캐시에 있는 것만 평가")
    parser.add_argument("--only", help="돌릴 전략 이름을 쉼표로 (예: S1,S2,S3). 나머지는 돌리지 않은 전략으로 기록한다")
    args = parser.parse_args()

    posts = load_posts()
    queries = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))
    title_to_id = {p.title: p.id for p in posts}
    full_texts = {p.id: full_text(p) for p in posts}
    for q in queries:
        missing = [t for t in q["relevant"] if t not in title_to_id]
        assert not missing, f"{q['id']}: 정답 제목이 seed에 없습니다: {missing}"
        if q["relevant"]:  # 근거 문장이 정답 글 중 하나에 실제로 있는지
            assert any(e in full_texts[title_to_id[t]] for t in q["relevant"] for e in q["evidence"]), f"{q['id']}: 근거 문장이 정답 글에 없습니다"

    embedder = Embedder(cached_only=args.cached_only)
    if args.cached_only:
        queries = [q for q in queries if embedder.has_query(q["query"])]
    print(f"모델 {embedder.model_name}, {embedder.dim}차원, 게시글 {len(posts)}개, 질문 {len(queries)}개")

    results, skipped = [], []
    only = set(args.only.split(",")) if args.only else None
    for name, desc, build, prefix in STRATEGIES:
        if only is not None and name not in only:
            skipped.append(name)
            continue
        before, sentences_before = embedder.calls, embedder.sentence_requests
        try:
            chunks = build(posts, embedder)
            doc_vecs = embedder.documents(chunks, prefix=prefix)
            query_vecs = embedder.queries([q["query"] for q in queries], prefix=prefix)
        except QuotaExhausted as e:
            print(f"{name}: 하루 embedding 한도를 다 써서 여기서 멈춥니다. {e}")
            skipped += [s[0] for s in STRATEGIES[STRATEGIES.index((name, desc, build, prefix)) :]]
            break
        except CacheMiss as e:
            print(f"{name}: 캐시에 없는 embedding이 있어 건너뜁니다 ({e})")
            skipped.append(name)
            continue
        rows = evaluate(chunks, doc_vecs, query_vecs, queries, title_to_id)
        lengths = [len(c.text) for c in chunks]
        # 색인 비용: chunk embedding + (의미 단위 분할이면) 자를 곳을 찾으려고 한 문장 embedding
        extra = len(chunks) + embedder.sentence_requests - sentences_before
        results.append(
            {
                "name": name,
                "desc": desc,
                "rows": rows,
                "chunks": len(chunks),
                "embeds": extra,
                "avg_len": mean(lengths),
                "max_len": max(lengths),
                "new_calls": embedder.calls - before,
            }
        )
        answerable = [r for r in rows if "r5" in r]
        print(
            f"{name:6} R@3 {mean(r['r3'] for r in answerable):.3f}  R@5 {mean(r['r5'] for r in answerable):.3f}  "
            f"MRR {mean(r['rr'] for r in answerable):.3f}  Ev@3 {mean(r['ev3'] for r in answerable):.3f}  "
            f"ctx@3 {mean(r['ctx3'] for r in rows):5.0f}  chunks {len(chunks):4}  (새 API 호출 {embedder.calls - before})"
        )

    write_report(results, skipped, posts, queries, embedder)
    print(f"\n결과: {RESULTS_FILE.relative_to(BACKEND_DIR)}")


def write_report(results, skipped, posts, queries, embedder) -> None:
    types = ["paraphrase", "comment", "long", "detail", "duplicate"]
    type_names = {
        "paraphrase": "다른 말로 바꾼 질문",
        "comment": "답이 댓글에 있음",
        "long": "긴 글의 한 부분",
        "detail": "긴 글의 세부 내용",
        "duplicate": "중복 검사용 초안",
    }
    count = defaultdict(int)
    for q in queries:
        count[q["type"]] += 1

    out = [
        "# chunking 전략 비교 결과",
        "",
        "`uv run python -m experiments.chunking.run`이 만든 파일입니다. 손으로 고치지 마세요.",
        "",
        f"- embedding: `{embedder.model_name}`, {embedder.dim}차원, cosine 유사도, 전체 비교(exact scan)",
        f"- 게시글 {len(posts)}개 (긴 글 5개 포함), 질문 {len(queries)}개: "
        + ", ".join(f"{type_names.get(t, '관련 글 없음')} {count[t]}" for t in types + ["none"]),
        "- 채점은 게시글 단위입니다. 검색된 chunk를 게시글로 바꾸고, 같은 글은 처음 나온 순위만 씁니다.",
        "- Recall@k: 정답 글 중 상위 k개 안에 든 비율의 평균. MRR: 첫 정답 순위의 역수 평균. 관련 글 없음 질문은 제외.",
        "- Evidence@3: 상위 3개 chunk 중에 정답 글의 근거 문장(queries.json의 evidence)이 들어 있는 chunk가 있는 비율. 글은 찾았어도 근거가 잘려 나간 chunk면 실패입니다.",
        "- 문맥 길이@3: 상위 3개 chunk의 글자 수 합(평균). RAG에서 LLM이 읽게 될 양입니다.",
        *([f"- **돌리지 않은 전략: {', '.join(skipped)}**"] if skipped else []),
        "",
        "## 전체",
        "",
        "| 전략 | 방법 | Recall@3 | Recall@5 | MRR | Evidence@3 | 문맥 길이@3 | chunk 수 | embedding 수 | 평균 길이 | 최대 길이 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        a = [x for x in r["rows"] if "r5" in x]
        out.append(
            f"| {r['name']} | {r['desc']} | {mean(x['r3'] for x in a):.3f} | {mean(x['r5'] for x in a):.3f} | "
            f"{mean(x['rr'] for x in a):.3f} | {mean(x['ev3'] for x in a):.3f} | {mean(x['ctx3'] for x in r['rows']):.0f} | "
            f"{r['chunks']} | {r['embeds']} | {r['avg_len']:.0f} | {r['max_len']} |"
        )

    out += ["", "embedding 수는 색인할 때 필요한 호출 수입니다(의미 단위 분할은 문장 embedding 포함). 질문 embedding은 빠져 있습니다.", ""]
    for metric, label in (("r5", "Recall@5"), ("ev3", "Evidence@3")):
        out += [f"## 질문 유형별 {label}", "", "| 전략 | " + " | ".join(f"{type_names[t]} ({count[t]})" for t in types) + " |", "| --- |" + " --- |" * len(types)]
        for r in results:
            cells = [f"{mean(x[metric] for x in r['rows'] if x['type'] == t):.3f}" for t in types]
            out.append(f"| {r['name']} | " + " | ".join(cells) + " |")
        out.append("")

    out += [
        "",
        "## 1등 유사도 분포 (\"근거 부족\" 임계값 참고)",
        "",
        "관련 글이 있는 질문과 없는 질문에서 1등 chunk의 cosine 유사도입니다. 두 분포가 겹치지 않을수록 임계값으로 가르기 쉽습니다.",
        "",
        "| 전략 | 관련 있음: 최소 / 평균 | 관련 없음: 평균 / 최대 | 간격 (있음 최소 - 없음 최대) |",
        "| --- | --- | --- | --- |",
    ]
    for r in results:
        yes = [x["top1"] for x in r["rows"] if x["type"] != "none"]
        no = [x["top1"] for x in r["rows"] if x["type"] == "none"]
        out.append(f"| {r['name']} | {min(yes):.3f} / {mean(yes):.3f} | {mean(no):.3f} / {max(no):.3f} | {min(yes) - max(no):+.3f} |")

    titles = {p.id: p.title for p in posts}
    out += ["", "## 질문별 첫 정답 순위", "", "숫자는 첫 정답 글의 순위입니다. 5보다 크면 굵게, 상위 3개 chunk에 근거 문장이 없으면 ✗를 붙입니다.", ""]
    out.append("| 질문 | " + " | ".join(r["name"] for r in results) + " |")
    out.append("| --- |" + " --- |" * len(results))
    for i, q in enumerate(queries):
        if not q["relevant"]:
            continue
        cells = []
        for r in results:
            row = r["rows"][i]
            rank = f"**{row['first_rank']}**" if row["first_rank"] > 5 else str(row["first_rank"])
            cells.append(rank + ("" if row["ev3"] else " ✗"))
        out.append(f"| {q['id']} {q['query'][:30]}… | " + " | ".join(cells) + " |")

    out += ["", "## 게시글 id", ""]
    out += [f"- {pid}: {t}" for pid, t in titles.items()]
    RESULTS_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
