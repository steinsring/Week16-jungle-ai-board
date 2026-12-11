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
}
