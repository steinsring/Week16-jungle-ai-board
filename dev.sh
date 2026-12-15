#!/usr/bin/env bash
# 개발 환경을 한 번에 실행한다: DB → 의존성 → seed → RAG 색인 → 백엔드 + 프론트엔드.
# Ctrl+C를 누르면 모두 함께 종료된다. DB 컨테이너는 계속 남는다(끄려면 docker compose down).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

step() { printf '\n\033[1m▶ %s\033[0m\n' "$1"; }

step "DB 시작 (localhost:5433)"
docker compose up -d --wait

if [ ! -f backend/.env ]; then
  cp backend/.env.example backend/.env
  printf '\033[33m! backend/.env를 만들었습니다. AI 기능을 쓰려면 API 키를 채워 주세요.\033[0m\n'
fi

step "의존성 확인"
(cd backend && uv sync --quiet)
(cd frontend && { [ -d node_modules ] || npm install; })

step "seed 확인"
(cd backend && uv run python -m app.seed)

step "RAG 색인 확인 (비어 있을 때만 embedding API로 만든다)"
(cd backend && uv run python -m app.index --if-empty) ||
  printf '\033[33m! 색인을 만들지 못했습니다. AI 도우미가 "근거 부족"만 답합니다. API 키를 확인한 뒤 cd backend && uv run python -m app.index\033[0m\n'

step "서버 시작 — 웹: http://localhost:5173  API 문서: http://localhost:8000/docs"

prefix() { awk -v p="$1" '{ print p " " $0; fflush() }'; }

# job control을 켜면 서버마다 자기 프로세스 그룹을 갖는다. 종료할 때 그 그룹만 통째로 끈다.
set -m
(cd backend && uv run uvicorn app.main:app --reload --port 8000 2>&1 | prefix "[api]") &
API_PID=$!
(cd frontend && npm run dev -- --port 5173 --strictPort 2>&1 | prefix "[web]") &
WEB_PID=$!

cleanup() {
  trap - EXIT INT TERM
  kill -TERM -"$API_PID" -"$WEB_PID" 2>/dev/null || true
  wait 2>/dev/null || true
  printf '\n서버를 종료했습니다. DB까지 끄려면: docker compose down\n'
}
trap cleanup EXIT INT TERM

# 한쪽 서버가 죽으면(포트 충돌 등) 다른 쪽도 함께 끈다.
while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null; do
  sleep 1
done
