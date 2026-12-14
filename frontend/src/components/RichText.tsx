import type { ReactNode } from "react"
import { Link } from "react-router"

import { cn } from "@/lib/utils"

/**
 * LLM이 쓴 글을 보여 준다. 줄바꿈을 지키고, **굵게**와 [#12] 같은 출처 표시(게시글 링크)만 해석한다.
 */
export function RichText({
  text,
  className,
}: {
  text: string
  className?: string
}) {
  return (
    <p className={cn("leading-relaxed whitespace-pre-wrap", className)}>
      {renderInline(text)}
    </p>
  )
}

function renderInline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|\[#\d+\])/).map((part, i) => {
    const citation = /^\[#(\d+)\]$/.exec(part)
    if (citation) {
      return (
        <Link
          key={i}
          to={`/posts/${citation[1]}`}
          className="font-medium text-primary underline decoration-primary/40 underline-offset-4 hover:decoration-primary"
        >
          {part}
        </Link>
      )
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={i}>{part.slice(2, -2)}</strong>
    }
    return part
  })
}
