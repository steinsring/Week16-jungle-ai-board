export type PostSummary = {
  id: number
  title: string
  author: string
  tags: string[]
  created_at: string
  comment_count: number
}

export type Comment = {
  id: number
  author: string
  body: string
  created_at: string
}

export type PostDetail = {
  id: number
  title: string
  body: string
  author: string
  tags: string[]
  created_at: string
  comments: Comment[]
}

export type PostInput = {
  title: string
  body: string
  author: string
  tags: string[]
}

export type CommentInput = {
  author: string
  body: string
}

export type RagSource = {
  post_id: number
  title: string
}

export type RagAnswer = {
  answer: string
  /** 근거 부족이면 true. 이때 sources는 비어 있다 */
  insufficient: boolean
  /** 답에 실제로 쓴 글 */
  sources: RagSource[]
  /** 검색된 글 전체. similarity는 가장 가까운 chunk의 cosine 유사도 */
  retrieved: (RagSource & { similarity: number })[]
}

export type AgentRequestType =
  | "board_question"
  | "duplicate_check"
  | "writing_help"
  | "comment_summary"
  | "moderation"
  | "weekly_report"

export type AgentToolUsage = { tool: string; calls: number; failed: number }

export type DraftCheck = {
  duplicate_level: "high" | "possible" | "low"
  duplicate_reason: string
  related_posts: { post_id: number; title: string; reason: string }[]
  suggestion: "new_post" | "comment"
  comment_post_id: number | null
  suggestion_reason: string
  improved_title: string
  recommended_tags: string[]
  /** recommended_tags 중 게시판에 없는 새 태그. 맞는 게시판 태그가 하나도 없을 때만 채워진다 */
  new_tags: string[]
  answer: string
}

export type AgentResult = {
  request_type: AgentRequestType
  label: string
  status: "completed" | "failed"
  answer: string
  /** "중복 글 확인" 유형일 때만 있다 */
  draft_check: DraftCheck | null
  /** 답변이 인용한 글(인용이 없으면 Agent가 읽은 글). tool 결과에 나온 글만 */
  references: RagSource[]
  /** 실제로 실행한 tool(처음 부른 순서) */
  tools_used: AgentToolUsage[]
  failures: { tool: string; error: string }[]
  blocked: { tool: string; reason: string }[]
  /** 한도 도달 같은 알림. 코드가 붙인다 */
  notes: string[]
  rounds: number
}

type ToolCallArgs = Record<string, unknown>

/** POST /api/agent/run이 SSE로 보내는 단계 이벤트. elapsed_ms는 실행 시작부터 걸린 시간 */
export type AgentEvent = { elapsed_ms: number } & (
  | { type: "started"; run_id: number; request: string }
  | {
      type: "classified"
      request_type: AgentRequestType | "other"
      label: string
      handled_as: AgentRequestType
      by: "screen" | "llm" | "fallback"
      reason: string
      tools: string[]
    }
  | {
      type: "decided"
      round: number
      tool_calls: { name: string; args: ToolCallArgs }[]
      available: string[]
      forced: boolean
    }
  | { type: "tool_started"; name: string; args: ToolCallArgs }
  | {
      type: "tool_finished"
      name: string
      args: ToolCallArgs
      ok: boolean
      error: string | null
      duration_ms: number
      summary: string | null
    }
  | { type: "blocked"; name: string; args: ToolCallArgs; reason: string }
  | { type: "limit"; message: string }
  | { type: "final"; result: AgentResult }
  | { type: "error"; message: string }
)

export type AgentRunInput = {
  request: string
  request_type?: AgentRequestType
  /** 작성 화면의 초안 원문. 중복 판정과 태그 추천에는 LLM이 옮겨 쓴 것 대신 이 원문이 들어간다 */
  draft?: { title: string; body: string }
}

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type FastApiValidationError = { loc: (string | number)[]; msg: string }

function errorMessage(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === "string") return detail
  if (Array.isArray(detail)) {
    return (detail as FastApiValidationError[])
      .map((e) => `${e.loc.at(-1)}: ${e.msg}`)
      .join("\n")
  }
  return `요청이 실패했습니다 (HTTP ${status})`
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  })
  const body = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, errorMessage(res.status, body))
  return body as T
}

export const api = {
  listPosts: () => request<PostSummary[]>("/api/posts"),
  getPost: (id: number) => request<PostDetail>(`/api/posts/${id}`),
  createPost: (input: PostInput) =>
    request<PostDetail>("/api/posts", {
      method: "POST",
      body: JSON.stringify(input),
    }),
  addComment: (postId: number, input: CommentInput) =>
    request<Comment>(`/api/posts/${postId}/comments`, {
      method: "POST",
      body: JSON.stringify(input),
    }),
  askRag: (question: string) =>
    request<RagAnswer>("/api/rag/ask", {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
  runAgent,
}

/**
 * Agent를 실행하고 단계 이벤트를 받는 대로 onEvent로 넘긴다. 스트림이 끝나면 resolve한다.
 * EventSource는 GET만 지원해서 fetch의 스트림을 직접 읽는다. 이벤트 하나는 "data: {JSON}" 줄과 빈 줄이다.
 */
async function runAgent(
  input: AgentRunInput,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch("/api/agent/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
    signal,
  })
  if (!res.ok || !res.body) {
    const body = await res.json().catch(() => null)
    throw new ApiError(res.status, errorMessage(res.status, body))
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ""
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    const messages = buffer.split("\n\n")
    buffer = messages.pop() ?? ""
    for (const message of messages) {
      const data = message
        .split("\n")
        .filter((line) => line.startsWith("data: "))
        .map((line) => line.slice(6))
        .join("\n")
      if (data) onEvent(JSON.parse(data) as AgentEvent)
    }
  }
}
