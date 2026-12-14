import { useEffect, useRef, useState } from "react"

import {
  api,
  type AgentEvent,
  type AgentResult,
  type AgentRunInput,
} from "@/lib/api"

/** Agent 실행 하나의 상태. 단계 이벤트가 도착하는 대로 events에 쌓인다. */
export function useAgentRun() {
  const [events, setEvents] = useState<AgentEvent[]>([])
  const [pending, setPending] = useState(false)
  const [requestError, setRequestError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  // 화면을 떠나면 읽던 스트림을 끊는다. 서버의 실행은 끝까지 돌고 기록이 남는다.
  useEffect(() => () => abortRef.current?.abort(), [])

  async function start(input: AgentRunInput) {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setEvents([])
    setRequestError(null)
    setPending(true)
    try {
      await api.runAgent(
        input,
        (event) => setEvents((prev) => [...prev, event]),
        controller.signal
      )
    } catch (err) {
      if (!controller.signal.aborted) setRequestError((err as Error).message)
    } finally {
      if (abortRef.current === controller) setPending(false)
    }
  }

  let result: AgentResult | null = null
  let runError: string | null = null
  for (const event of events) {
    if (event.type === "final") result = event.result
    if (event.type === "error") runError = event.message
  }
  const started = events.length > 0 || pending

  return {
    events,
    pending,
    started,
    result,
    error: requestError ?? runError,
    start,
  }
}
