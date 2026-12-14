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
}
