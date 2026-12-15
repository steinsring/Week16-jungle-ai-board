import type { ReactNode } from "react"
import { Link } from "react-router"
import { FileTextIcon, MessageSquareIcon, SquarePenIcon } from "lucide-react"

import { RichText } from "@/components/RichText"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Separator } from "@/components/ui/separator"
import type { AgentResult } from "@/lib/api"

const LEVELS = {
  high: { label: "중복 가능성 높음", variant: "destructive" },
  possible: { label: "겹치는 글 있음", variant: "secondary" },
  low: { label: "중복 아님", variant: "outline" },
} as const

type Props = {
  result: AgentResult
  onApplyTitle: (title: string) => void
  onApplyTags: (tags: string[]) => void
}

/** "AI로 점검" 결과: 중복 가능성, 새 글/댓글 제안, 개선된 제목과 추천 태그([적용]), 관련 게시글. */
export function DraftCheckView({ result, onApplyTitle, onApplyTags }: Props) {
  const check = result.draft_check
  if (!check) {
    // 최종 답변 LLM이 실패하면 구조화 결과가 없다. 안내 문구만 보여 준다
    return (
      <Card>
        <CardContent>
          <RichText text={result.answer} />
        </CardContent>
      </Card>
    )
  }
  const level = LEVELS[check.duplicate_level]
  const newTags = new Set(check.new_tags ?? [])

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          점검 결과 <Badge variant={level.variant}>{level.label}</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4 text-sm">
        <RichText text={check.answer} />
        <Separator />

        <Section title="제안">
          <div className="flex items-center gap-2 font-medium">
            {check.suggestion === "comment" ? (
              <>
                <MessageSquareIcon className="size-4" /> 기존 글에 댓글 달기
              </>
            ) : (
              <>
                <SquarePenIcon className="size-4" /> 새 글로 올리기
              </>
            )}
          </div>
          <RichText
            text={check.suggestion_reason}
            className="text-muted-foreground"
          />
          {check.suggestion === "comment" && check.comment_post_id !== null && (
            <Button
              variant="outline"
              size="sm"
              className="self-start"
              render={<Link to={`/posts/${check.comment_post_id}`} />}
              nativeButton={false}
            >
              #{check.comment_post_id} 글로 가기
            </Button>
          )}
        </Section>

        <Section title="중복 판단">
          <RichText
            text={check.duplicate_reason}
            className="text-muted-foreground"
          />
        </Section>

        <Section title="추천 제목">
          <div className="flex items-start justify-between gap-2">
            <span className="font-medium">{check.improved_title}</span>
            <Button
              size="sm"
              variant="outline"
              onClick={() => onApplyTitle(check.improved_title)}
            >
              적용
            </Button>
          </div>
        </Section>

        <Section title="추천 태그">
          {check.recommended_tags.length > 0 ? (
            <div className="flex items-start justify-between gap-2">
              <div className="flex flex-col gap-1">
                <div className="flex flex-wrap gap-1">
                  {check.recommended_tags.map((tag) =>
                    newTags.has(tag) ? (
                      <Badge key={tag} variant="outline">
                        #{tag} · 새 태그
                      </Badge>
                    ) : (
                      <Badge key={tag} variant="secondary">
                        #{tag}
                      </Badge>
                    ),
                  )}
                </div>
                {newTags.size > 0 && (
                  <p className="text-muted-foreground">
                    게시판에 맞는 태그가 없어 새 태그를 제안합니다.
                  </p>
                )}
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={() => onApplyTags(check.recommended_tags)}
              >
                적용
              </Button>
            </div>
          ) : (
            <p className="text-muted-foreground">추천할 태그를 찾지 못했습니다.</p>
          )}
        </Section>

        {check.related_posts.length > 0 && (
          <Section title="관련 게시글">
            <ul className="flex flex-col gap-2">
              {check.related_posts.map((post) => (
                <li key={post.post_id} className="flex flex-col gap-0.5">
                  <Link
                    to={`/posts/${post.post_id}`}
                    className="inline-flex items-center gap-2 underline-offset-4 hover:underline"
                  >
                    <FileTextIcon className="size-4 shrink-0 text-muted-foreground" />
                    <span className="text-muted-foreground">
                      #{post.post_id}
                    </span>
                    <span className="truncate">{post.title}</span>
                  </Link>
                  <span className="pl-6 text-muted-foreground">
                    {post.reason}
                  </span>
                </li>
              ))}
            </ul>
          </Section>
        )}
      </CardContent>
    </Card>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-1.5">
      <h3 className="font-medium">{title}</h3>
      {children}
    </section>
  )
}
