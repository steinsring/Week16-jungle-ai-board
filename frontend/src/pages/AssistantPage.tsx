import {
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react"
import { Link } from "react-router"
import {
  BotIcon,
  ChevronDownIcon,
  FileTextIcon,
  SearchXIcon,
  SendIcon,
} from "lucide-react"

import { ErrorAlert } from "@/components/ErrorAlert"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field"
import { Skeleton } from "@/components/ui/skeleton"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { api, type RagAnswer } from "@/lib/api"

const EXAMPLE_QUESTIONS = [
  "malloc lab에서 realloc 이용률을 올리려면 어떻게 하나요?",
  "우선순위 역전 문제는 어떻게 해결하나요?",
  "쿠버네티스 파드가 계속 재시작돼요",
]

/** 게시판 글을 근거로 답하는 RAG 화면. 질문 입력, 답변, 참고 게시글, 검색된 글을 보여 준다. */
export function AssistantPage() {
  const [question, setQuestion] = useState("")
  const [asked, setAsked] = useState<string | null>(null)
  const [result, setResult] = useState<RagAnswer | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function ask(text: string) {
    const q = text.trim()
    if (!q || pending) return
    setPending(true)
    setError(null)
    setResult(null)
    setAsked(q)
    try {
      setResult(await api.askRag(q))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setPending(false)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    void ask(question)
  }

  function submitOnCtrlEnter(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault()
      void ask(question)
    }
  }

  function askExample(example: string) {
    setQuestion(example)
    void ask(example)
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="font-heading text-2xl font-semibold">AI 도우미</h1>
        <p className="text-muted-foreground">
          게시판의 글과 댓글을 근거로 답합니다. 근거가 없으면 없다고 말합니다.
        </p>
      </div>

      <form onSubmit={submit} className="flex flex-col gap-3">
        <Field>
          <FieldLabel htmlFor="rag-question">질문</FieldLabel>
          <Textarea
            id="rag-question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={submitOnCtrlEnter}
            placeholder="예: pintos에서 timer_sleep을 바쁜 대기 없이 구현하려면?"
            rows={3}
            maxLength={1000}
          />
          <FieldDescription>Ctrl+Enter(⌘+Enter)로 보냅니다.</FieldDescription>
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" disabled={pending || !question.trim()}>
            {pending ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <SendIcon data-icon="inline-start" />
            )}
            질문하기
          </Button>
          <span className="text-sm text-muted-foreground">예시:</span>
          {EXAMPLE_QUESTIONS.map((example) => (
            <Button
              key={example}
              type="button"
              variant="outline"
              size="sm"
              disabled={pending}
              onClick={() => askExample(example)}
            >
              {example}
            </Button>
          ))}
        </div>
      </form>

      {error && <ErrorAlert title="답변을 받지 못했습니다" message={error} />}
      {pending && <AnswerSkeleton />}
      {result && asked && <AnswerView question={asked} result={result} />}
      {!pending && !result && !error && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <BotIcon />
            </EmptyMedia>
            <EmptyTitle>무엇이든 물어보세요</EmptyTitle>
            <EmptyDescription>
              관련 게시글을 찾아 답하고, 답에 쓴 글을 출처로 보여 줍니다.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
    </div>
  )
}

function AnswerSkeleton() {
  return (
    <Card>
      <CardHeader>
        <Skeleton className="h-5 w-24" />
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <Skeleton className="h-4" />
        <Skeleton className="h-4" />
        <Skeleton className="h-4 w-2/3" />
      </CardContent>
    </Card>
  )
}

function AnswerView({
  question,
  result,
}: {
  question: string
  result: RagAnswer
}) {
  const cited = new Set(result.sources.map((s) => s.post_id))
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>답변</CardTitle>
          <CardDescription>{question}</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {result.insufficient ? (
            <Alert>
              <SearchXIcon />
              <AlertTitle>근거 부족</AlertTitle>
              <AlertDescription>{result.answer}</AlertDescription>
            </Alert>
          ) : (
            <p className="leading-relaxed whitespace-pre-wrap">
              {linkCitations(result.answer)}
            </p>
          )}

          {result.sources.length > 0 && (
            <section className="flex flex-col gap-2">
              <h2 className="text-sm font-medium">참고 게시글</h2>
              <ul className="flex flex-col gap-1">
                {result.sources.map((source) => (
                  <li key={source.post_id}>
                    <Link
                      to={`/posts/${source.post_id}`}
                      className="inline-flex items-center gap-2 text-sm underline-offset-4 hover:underline"
                    >
                      <FileTextIcon className="size-4 text-muted-foreground" />
                      <span className="text-muted-foreground">
                        #{source.post_id}
                      </span>
                      {source.title}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </CardContent>
      </Card>

      {result.retrieved.length > 0 && (
        <Collapsible className="rounded-xl border">
          <CollapsibleTrigger
            render={
              <Button
                variant="ghost"
                className="group w-full justify-between"
              />
            }
          >
            검색된 글 {result.retrieved.length}개
            <ChevronDownIcon
              data-icon="inline-end"
              className="transition-transform group-data-[panel-open]:rotate-180"
            />
          </CollapsibleTrigger>
          <CollapsibleContent>
            <div className="flex flex-col gap-2 px-4 pb-4">
              <p className="text-sm text-muted-foreground">
                질문과 가까운 순서입니다. 숫자는 가장 가까운 부분의 cosine
                유사도(1에 가까울수록 비슷함)입니다.
              </p>
              <ul className="flex flex-col divide-y">
                {result.retrieved.map((post) => (
                  <li
                    key={post.post_id}
                    className="flex items-center gap-3 py-2 text-sm"
                  >
                    <Badge variant="secondary" className="tabular-nums">
                      {post.similarity.toFixed(3)}
                    </Badge>
                    <Link
                      to={`/posts/${post.post_id}`}
                      className="min-w-0 flex-1 truncate underline-offset-4 hover:underline"
                    >
                      <span className="text-muted-foreground">
                        #{post.post_id}
                      </span>{" "}
                      {post.title}
                    </Link>
                    {cited.has(post.post_id) && (
                      <Badge variant="outline">답에 사용</Badge>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          </CollapsibleContent>
        </Collapsible>
      )}
    </div>
  )
}

/** 답변 본문의 [#12] 같은 출처 표시를 게시글 링크로 바꾼다. */
function linkCitations(answer: string): ReactNode[] {
  return answer.split(/(\[#\d+\])/).map((part, i) => {
    const match = /^\[#(\d+)\]$/.exec(part)
    if (!match) return part
    return (
      <Link
        key={i}
        to={`/posts/${match[1]}`}
        className="font-medium text-primary underline-offset-4 hover:underline"
      >
        {part}
      </Link>
    )
  })
}
