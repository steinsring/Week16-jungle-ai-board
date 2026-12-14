import { useEffect, useState, type FormEvent } from "react"
import { Link, useParams } from "react-router"
import { SparklesIcon } from "lucide-react"

import { AgentRunView } from "@/components/agent/AgentRunView"
import { ErrorAlert } from "@/components/ErrorAlert"
import { TagList } from "@/components/TagList"
import { Button } from "@/components/ui/button"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { ApiError, api, type Comment, type PostDetail } from "@/lib/api"
import { formatDateTime, savedAuthor } from "@/lib/format"
import { useAgentRun } from "@/lib/useAgentRun"

export function PostDetailPage() {
  const postId = Number(useParams().postId)
  // 다른 게시글로 이동하면 key가 바뀌어 상태가 새로 시작된다.
  return <PostView key={postId} postId={postId} />
}

function PostView({ postId }: { postId: number }) {
  const [post, setPost] = useState<PostDetail | null>(null)
  const [error, setError] = useState<ApiError | Error | null>(null)
  const summary = useAgentRun()

  useEffect(() => {
    let ignore = false
    api
      .getPost(postId)
      .then((data) => !ignore && setPost(data))
      .catch((e: Error) => !ignore && setError(e))
    return () => {
      ignore = true
    }
  }, [postId])

  if (error instanceof ApiError && error.status === 404) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>게시글을 찾을 수 없습니다</EmptyTitle>
          <EmptyDescription>
            삭제되었거나 주소가 잘못되었습니다.
          </EmptyDescription>
        </EmptyHeader>
        <EmptyContent>
          <Button
            variant="outline"
            render={<Link to="/" />}
            nativeButton={false}
          >
            목록으로
          </Button>
        </EmptyContent>
      </Empty>
    )
  }
  if (error)
    return (
      <ErrorAlert
        title="게시글을 불러오지 못했습니다"
        message={error.message}
      />
    )
  if (post === null) {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-4 w-1/3" />
        <Skeleton className="h-40" />
      </div>
    )
  }

  const addComment = (comment: Comment) =>
    setPost(
      (prev) => prev && { ...prev, comments: [...prev.comments, comment] }
    )

  return (
    <div className="flex flex-col gap-8">
      <article className="flex flex-col gap-4">
        <h1 className="font-heading text-2xl font-semibold">{post.title}</h1>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
          <span>{post.author}</span>
          <time dateTime={post.created_at}>
            {formatDateTime(post.created_at)}
          </time>
          <TagList tags={post.tags} />
        </div>
        <Separator />
        <p className="leading-relaxed whitespace-pre-wrap">{post.body}</p>
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            disabled={summary.pending}
            onClick={() =>
              void summary.start({
                request_type: "comment_summary",
                request: `게시글 #${post.id} "${post.title}"의 질문과 댓글 흐름을 정리해 줘.`,
              })
            }
          >
            {summary.pending ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <SparklesIcon data-icon="inline-start" />
            )}
            AI 요약
          </Button>
          <span className="text-sm text-muted-foreground">
            Agent가 글과 댓글을 읽고 흐름을 정리합니다.
          </span>
        </div>
        {summary.started && (
          <AgentRunView
            events={summary.events}
            pending={summary.pending}
            result={summary.result}
            error={summary.error}
          />
        )}
      </article>

      <section className="flex flex-col gap-4">
        <h2 className="font-heading text-lg font-semibold">
          댓글 {post.comments.length}
        </h2>
        {post.comments.length > 0 && (
          <ul className="flex flex-col divide-y rounded-xl border">
            {post.comments.map((comment) => (
              <li key={comment.id} className="flex flex-col gap-1 px-4 py-3">
                <div className="flex gap-3 text-sm text-muted-foreground">
                  <span className="font-medium text-foreground">
                    {comment.author}
                  </span>
                  <time dateTime={comment.created_at}>
                    {formatDateTime(comment.created_at)}
                  </time>
                </div>
                <p className="leading-relaxed whitespace-pre-wrap">
                  {comment.body}
                </p>
              </li>
            ))}
          </ul>
        )}
        <CommentForm postId={post.id} onCreated={addComment} />
      </section>
    </div>
  )
}

function CommentForm({
  postId,
  onCreated,
}: {
  postId: number
  onCreated: (comment: Comment) => void
}) {
  const [author, setAuthor] = useState(savedAuthor.get)
  const [body, setBody] = useState("")
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setPending(true)
    setError(null)
    try {
      const comment = await api.addComment(postId, { author, body })
      savedAuthor.set(author)
      setBody("")
      onCreated(comment)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setPending(false)
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <FieldGroup>
        <Field>
          <FieldLabel htmlFor="comment-author">작성자</FieldLabel>
          <Input
            id="comment-author"
            value={author}
            onChange={(e) => setAuthor(e.target.value)}
            maxLength={50}
            required
          />
        </Field>
        <Field>
          <FieldLabel htmlFor="comment-body">댓글</FieldLabel>
          <Textarea
            id="comment-body"
            value={body}
            onChange={(e) => setBody(e.target.value)}
            rows={3}
            required
          />
        </Field>
      </FieldGroup>
      {error && (
        <ErrorAlert title="댓글을 저장하지 못했습니다" message={error} />
      )}
      <div>
        <Button type="submit" disabled={pending}>
          {pending && <Spinner data-icon="inline-start" />}
          댓글 등록
        </Button>
      </div>
    </form>
  )
}
