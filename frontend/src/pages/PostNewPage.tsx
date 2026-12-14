import { useState, type FormEvent } from "react"
import { useNavigate } from "react-router"
import { SparklesIcon } from "lucide-react"

import { AgentRunView } from "@/components/agent/AgentRunView"
import { DraftCheckView } from "@/components/agent/DraftCheckView"
import { ErrorAlert } from "@/components/ErrorAlert"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/lib/api"
import { parseTags, savedAuthor } from "@/lib/format"
import { useAgentRun } from "@/lib/useAgentRun"

export function PostNewPage() {
  const navigate = useNavigate()
  const [title, setTitle] = useState("")
  const [body, setBody] = useState("")
  const [tags, setTags] = useState("")
  const [author, setAuthor] = useState(savedAuthor.get)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const check = useAgentRun()

  /** 통합 시나리오: Agent가 비슷한 글을 찾고, 상세를 읽고, 중복 가능성과 제목·태그를 제안한다. 저장은 사용자가 한다. */
  function checkWithAi() {
    void check.start({
      request_type: "duplicate_check",
      request: [
        "다음 초안을 게시판에 새 글로 올려도 될지 점검해 줘. 비슷한 글이 이미 있는지, 새 글과 기존 글 댓글 중 무엇이 나을지, 더 나은 제목과 태그를 알려 줘.",
        "",
        `제목: ${title.trim() || "(없음)"}`,
        `태그: ${tags.trim() || "(없음)"}`,
        "본문:",
        body.trim(),
      ].join("\n"),
      draft: { title: title.trim(), body: body.trim() },
    })
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setPending(true)
    setError(null)
    try {
      const post = await api.createPost({
        title,
        body,
        author,
        tags: parseTags(tags),
      })
      savedAuthor.set(author)
      navigate(`/posts/${post.id}`)
    } catch (err) {
      setError((err as Error).message)
      setPending(false)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="font-heading text-2xl font-semibold">글쓰기</h1>
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_400px]">
        <form onSubmit={submit} className="flex flex-col gap-4">
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="post-title">제목</FieldLabel>
              <Input
                id="post-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={200}
                required
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="post-body">본문</FieldLabel>
              <Textarea
                id="post-body"
                value={body}
                onChange={(e) => setBody(e.target.value)}
                rows={12}
                required
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="post-tags">태그</FieldLabel>
              <Input
                id="post-tags"
                value={tags}
                onChange={(e) => setTags(e.target.value)}
                placeholder="OS, 스레드, 문맥교환"
              />
              <FieldDescription>
                쉼표나 공백으로 구분합니다. 최대 10개.
              </FieldDescription>
            </Field>
            <Field>
              <FieldLabel htmlFor="post-author">작성자</FieldLabel>
              <Input
                id="post-author"
                value={author}
                onChange={(e) => setAuthor(e.target.value)}
                maxLength={50}
                required
              />
            </Field>
          </FieldGroup>
          {error && (
            <ErrorAlert title="게시글을 저장하지 못했습니다" message={error} />
          )}
          <div className="flex gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={checkWithAi}
              disabled={check.pending || !body.trim()}
            >
              {check.pending ? (
                <Spinner data-icon="inline-start" />
              ) : (
                <SparklesIcon data-icon="inline-start" />
              )}
              AI로 점검
            </Button>
            <Button type="submit" disabled={pending}>
              {pending && <Spinner data-icon="inline-start" />}
              저장
            </Button>
          </div>
        </form>

        <aside className="flex flex-col gap-4">
          {check.started ? (
            <AgentRunView
              events={check.events}
              pending={check.pending}
              result={check.result}
              error={check.error}
              renderResult={(result) => (
                <DraftCheckView
                  result={result}
                  onApplyTitle={setTitle}
                  onApplyTags={(recommended) => setTags(recommended.join(", "))}
                />
              )}
            />
          ) : (
            <Card>
              <CardHeader>
                <CardTitle>AI 점검</CardTitle>
                <CardDescription>
                  중복 가능성, 추천 제목과 태그, 참고 게시글
                </CardDescription>
              </CardHeader>
              <CardContent>
                <Empty>
                  <EmptyHeader>
                    <EmptyMedia variant="icon">
                      <SparklesIcon />
                    </EmptyMedia>
                    <EmptyTitle>올리기 전에 점검해 보세요</EmptyTitle>
                    <EmptyDescription>
                      본문을 쓰고 "AI로 점검"을 누르면 Agent가 비슷한 글을 찾아
                      읽고 새 글로 올릴지, 기존 글에 댓글을 달지 제안합니다.
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              </CardContent>
            </Card>
          )}
        </aside>
      </div>
    </div>
  )
}
