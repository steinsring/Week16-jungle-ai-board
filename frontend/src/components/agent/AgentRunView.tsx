import type { ReactNode } from "react"
import {
  BanIcon,
  ChevronDownIcon,
  CircleAlertIcon,
  InfoIcon,
  WrenchIcon,
} from "lucide-react"

import { AgentSteps } from "@/components/agent/AgentSteps"
import { ErrorAlert } from "@/components/ErrorAlert"
import { PostLinks } from "@/components/PostLinks"
import { RichText } from "@/components/RichText"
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
import type { AgentEvent, AgentResult } from "@/lib/api"

type Props = {
  events: AgentEvent[]
  pending: boolean
  result: AgentResult | null
  error: string | null
  /** 결과 본문. 주지 않으면 답변 카드를 보여 준다 */
  renderResult?: (result: AgentResult) => ReactNode
}

/**
 * Agent 실행 하나를 보여 준다. 실행 중에는 단계 로그를 바로 보여 주고,
 * 끝나면 결과, 사용한 tool, 실패와 알림을 보여 주고 단계 로그는 접어 둔다.
 */
export function AgentRunView({
  events,
  pending,
  result,
  error,
  renderResult,
}: Props) {
  if (!result) {
    return (
      <div className="flex flex-col gap-4">
        {error && (
          <ErrorAlert title="Agent 실행에 실패했습니다" message={error} />
        )}
        {events.length > 0 || pending ? (
          <Card>
            <CardHeader>
              <CardTitle>실행 단계</CardTitle>
              <CardDescription>
                Agent가 판단하고 tool을 부르는 과정입니다.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <AgentSteps events={events} running={pending} />
            </CardContent>
          </Card>
        ) : null}
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4">
      {renderResult ? renderResult(result) : <AnswerCard result={result} />}
      <AgentReport result={result} />
      <Collapsible className="rounded-xl border">
        <CollapsibleTrigger
          render={
            <Button variant="ghost" className="group w-full justify-between" />
          }
        >
          실행 단계 {events.length}개
          <ChevronDownIcon
            data-icon="inline-end"
            className="transition-transform group-data-[panel-open]:rotate-180"
          />
        </CollapsibleTrigger>
        <CollapsibleContent>
          <div className="px-4 pb-4">
            <AgentSteps events={events} running={false} />
          </div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}

function AnswerCard({ result }: { result: AgentResult }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>답변</CardTitle>
        <CardDescription>요청 유형: {result.label}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <RichText text={result.answer} />
        <PostLinks posts={result.references} />
      </CardContent>
    </Card>
  )
}

/** 사용한 tool, 실패, 차단, 알림. 모두 LLM이 아니라 서버 코드가 실행 기록으로 만든 값이다. */
export function AgentReport({ result }: { result: AgentResult }) {
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="inline-flex items-center gap-1 text-muted-foreground">
          <WrenchIcon className="size-4" />
          사용한 tool
        </span>
        {result.tools_used.length === 0 && (
          <span className="text-muted-foreground">없음</span>
        )}
        {result.tools_used.map((t) => (
          <Badge key={t.tool} variant={t.failed ? "destructive" : "secondary"}>
            {t.tool}
            {t.calls > 1 && ` ×${t.calls}`}
            {t.failed > 0 && ` (실패 ${t.failed})`}
          </Badge>
        ))}
      </div>
      {result.failures.length > 0 && (
        <Alert variant="destructive">
          <CircleAlertIcon />
          <AlertTitle>실패한 tool</AlertTitle>
          <AlertDescription>
            <ul className="flex flex-col gap-1">
              {result.failures.map((f, i) => (
                <li key={i}>
                  <code className="font-mono text-xs">{f.tool}</code>: {f.error}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      {result.blocked.length > 0 && (
        <Alert>
          <BanIcon />
          <AlertTitle>막은 호출 {result.blocked.length}개</AlertTitle>
          <AlertDescription>
            <ul className="flex flex-col gap-1">
              {result.blocked.map((b, i) => (
                <li key={i}>
                  <code className="font-mono text-xs">{b.tool}</code>:{" "}
                  {b.reason}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}
      {result.notes.map((note) => (
        <Alert key={note}>
          <InfoIcon />
          <AlertDescription>{note}</AlertDescription>
        </Alert>
      ))}
    </div>
  )
}
