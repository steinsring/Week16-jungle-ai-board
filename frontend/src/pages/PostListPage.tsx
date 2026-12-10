import { useEffect, useState } from "react"
import { Link } from "react-router"
import { MessageSquareIcon, PenLineIcon } from "lucide-react"

import { ErrorAlert } from "@/components/ErrorAlert"
import { TagList } from "@/components/TagList"
import { Button } from "@/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"
import { api, type PostSummary } from "@/lib/api"
import { formatDateTime } from "@/lib/format"

export function PostListPage() {
  const [posts, setPosts] = useState<PostSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false
    api
      .listPosts()
      .then((data) => !ignore && setPosts(data))
      .catch((e: Error) => !ignore && setError(e.message))
    return () => {
      ignore = true
    }
  }, [])

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <h1 className="font-heading text-2xl font-semibold">게시판</h1>
        <Button render={<Link to="/new" />} nativeButton={false}>
          <PenLineIcon data-icon="inline-start" />
          글쓰기
        </Button>
      </div>

      {error && <ErrorAlert title="게시글을 불러오지 못했습니다" message={error} />}

      {!error && posts === null && (
        <div className="flex flex-col gap-3">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-20" />
          ))}
        </div>
      )}

      {posts?.length === 0 && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyTitle>아직 게시글이 없습니다</EmptyTitle>
            <EmptyDescription>첫 글을 써 보세요.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}

      {posts && posts.length > 0 && (
        <ul className="flex flex-col divide-y rounded-xl border">
          {posts.map((post) => (
            <li key={post.id} className="flex flex-col gap-2 px-4 py-3">
              <Link to={`/posts/${post.id}`} className="font-medium hover:underline">
                {post.title}
              </Link>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
                <span>{post.author}</span>
                <time dateTime={post.created_at}>{formatDateTime(post.created_at)}</time>
                <span className="inline-flex items-center gap-1">
                  <MessageSquareIcon className="size-3.5" aria-hidden />
                  <span className="sr-only">댓글</span>
                  {post.comment_count}
                </span>
                <TagList tags={post.tags} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
