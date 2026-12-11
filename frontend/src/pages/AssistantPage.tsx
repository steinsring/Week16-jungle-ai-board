import { BotIcon } from "lucide-react"

import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty"

/** 질문 입력, 답변, 참고 게시글 목록이 들어갈 화면. RAG(/api/rag/ask) 구현 후 채운다. */
export function AssistantPage() {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="font-heading text-2xl font-semibold">AI 도우미</h1>
      <Empty className="border">
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <BotIcon />
          </EmptyMedia>
          <EmptyTitle>RAG 구현 후 열립니다</EmptyTitle>
          <EmptyDescription>
            게시판 데이터를 근거로 질문에 답하고, 참고한 게시글을 함께 보여 줄 화면입니다.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    </div>
  )
}
