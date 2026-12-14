import type { ReactNode } from "react"
import {
  BanIcon,
  BrainIcon,
  CheckIcon,
  CircleAlertIcon,
  FlagIcon,
  ListChecksIcon,
  OctagonAlertIcon,
  PlayIcon,
  XIcon,
} from "lucide-react"

import { Spinner } from "@/components/ui/spinner"
import type { AgentEvent } from "@/lib/api"

const CLASSIFIED_BY = {
  screen: "화면 지정",
  llm: "LLM 분류",
  fallback: "분류 실패",
} as const

/** Agent 실행 단계를 도착한 순서대로 보여 준다. 끝나지 않은 tool 호출은 spinner로 표시한다. */
export function AgentSteps({
  events,
  running,
}: {
  events: AgentEvent[]
  running: boolean
}) {
  const lines = events.flatMap(
    (event, i): { event: AgentEvent; node: ReactNode }[] => {
      // tool_started는 짝이 되는 tool_finished가 아직 없을 때만 "실행 중"으로 보여 준다
      if (event.type === "tool_started") {
        const finished = events
          .slice(i + 1)
          .some(
            (e) =>
              e.type === "tool_finished" &&
              e.name === event.name &&
              sameArgs(e.args, event.args)
          )
        return finished ? [] : [{ event, node: describe(event, running) }]
      }
      return [{ event, node: describe(event, running) }]
    }
  )

  return (
    <ol className="flex flex-col gap-2 text-sm">
      {lines.map(({ event, node }, i) => (
        <li key={i} className="flex gap-3">
          <span className="w-12 shrink-0 text-right text-muted-foreground tabular-nums">
            {(event.elapsed_ms / 1000).toFixed(1)}s
          </span>
          <div className="flex min-w-0 flex-1 gap-2">{node}</div>
        </li>
      ))}
      {running && lines.at(-1)?.event.type !== "tool_started" && (
        <li className="flex gap-3 text-muted-foreground">
          <span className="w-12 shrink-0" />
          <Spinner />
          <span>진행 중…</span>
        </li>
      )}
    </ol>
  )
}

function describe(event: AgentEvent, running: boolean): ReactNode {
  switch (event.type) {
    case "started":
      return line(<PlayIcon />, `실행 #${event.run_id} 시작`)
    case "classified":
      return line(
        <BrainIcon />,
        <>
          요청 유형: <strong>{event.label}</strong> ({CLASSIFIED_BY[event.by]})
          {event.handled_as !== event.request_type &&
            " → 게시판 질문 답변으로 처리"}
          <Muted>
            {event.reason} · 쓸 수 있는 tool: {event.tools.join(", ")}
          </Muted>
        </>
      )
    case "decided":
      return event.tool_calls.length > 0
        ? line(
            <ListChecksIcon />,
            <>
              라운드 {event.round}:{" "}
              <Code>{event.tool_calls.map((c) => c.name).join(", ")}</Code> 호출
              {event.forced && (
                <Muted>첫 라운드는 tool 호출을 강제합니다</Muted>
              )}
            </>
          )
        : line(
            <ListChecksIcon />,
            `라운드 ${event.round}: 정보가 충분하다고 판단`
          )
    case "tool_started":
      return line(
        running ? <Spinner /> : <CircleAlertIcon />,
        <>
          <Code>{event.name}</Code> {formatArgs(event.args)} 실행 중
        </>
      )
    case "tool_finished":
      return line(
        event.ok ? <CheckIcon /> : <XIcon className="text-destructive" />,
        <>
          <Code>{event.name}</Code> {formatArgs(event.args)}{" "}
          <span className="text-muted-foreground tabular-nums">
            {event.duration_ms}ms
          </span>
          {event.ok ? (
            event.summary && <Muted>{event.summary}</Muted>
          ) : (
            <span className="block text-destructive">{event.error}</span>
          )}
        </>
      )
    case "blocked":
      return line(
        <BanIcon />,
        <>
          <Code>{event.name}</Code> {formatArgs(event.args)} 차단
          <Muted>{event.reason}</Muted>
        </>
      )
    case "limit":
      return line(<OctagonAlertIcon />, event.message)
    case "final":
      return line(<FlagIcon />, `최종 답변 작성 (${event.result.rounds}라운드)`)
    case "error":
      return line(<XIcon className="text-destructive" />, event.message)
  }
}

function line(icon: ReactNode, content: ReactNode) {
  return (
    <>
      <span className="mt-0.5 shrink-0 text-muted-foreground [&_svg]:size-4">
        {icon}
      </span>
      <div className="min-w-0 flex-1 break-words">{content}</div>
    </>
  )
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="block text-muted-foreground">{children}</span>
}

function Code({ children }: { children: ReactNode }) {
  return (
    <code className="rounded bg-muted px-1 py-0.5 font-mono text-xs">
      {children}
    </code>
  )
}

function formatArgs(args: Record<string, unknown>): string {
  const parts = Object.entries(args).map(([key, value]) => {
    const text = typeof value === "string" ? value : JSON.stringify(value)
    return `${key}=${text.length > 24 ? `${text.slice(0, 24)}…` : text}`
  })
  return parts.length ? `(${parts.join(", ")})` : "()"
}

function sameArgs(
  a: Record<string, unknown>,
  b: Record<string, unknown>
): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}
