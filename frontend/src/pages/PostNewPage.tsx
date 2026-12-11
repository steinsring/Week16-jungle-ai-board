import { useState, type FormEvent } from "react"
import { useNavigate } from "react-router"
import { SparklesIcon } from "lucide-react"

import { ErrorAlert } from "@/components/ErrorAlert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { api } from "@/lib/api"
import { parseTags, savedAuthor } from "@/lib/format"

export function PostNewPage() {
  const navigate = useNavigate()
  const [title, setTitle] = useState("")
  const [body, setBody] = useState("")
  const [tags, setTags] = useState("")
  const [author, setAuthor] = useState(savedAuthor.get)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setPending(true)
    setError(null)
    try {
      const post = await api.createPost({ title, body, author, tags: parseTags(tags) })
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
      <div className="grid gap-6 md:grid-cols-[1fr_320px]">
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
              <FieldDescription>쉼표나 공백으로 구분합니다. 최대 10개.</FieldDescription>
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
          {error && <ErrorAlert title="게시글을 저장하지 못했습니다" message={error} />}
          <div className="flex gap-2">
            {/* Agent의 "중복 글 확인 + 글쓰기 보조"를 구현한 뒤 연결한다. */}
            <Button type="button" variant="outline" disabled>
              <SparklesIcon data-icon="inline-start" />
              AI로 점검
            </Button>
            <Button type="submit" disabled={pending}>
              {pending && <Spinner data-icon="inline-start" />}
              저장
            </Button>
          </div>
        </form>

        <Card>
          <CardHeader>
            <CardTitle>AI 점검 결과</CardTitle>
            <CardDescription>중복 가능성, 추천 제목과 태그, 참고 게시글</CardDescription>
          </CardHeader>
          <CardContent>
            <Empty>
              <EmptyHeader>
                <EmptyTitle>아직 결과가 없습니다</EmptyTitle>
                <EmptyDescription>Agent 구현 후 "AI로 점검"이 연결됩니다.</EmptyDescription>
              </EmptyHeader>
            </Empty>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
