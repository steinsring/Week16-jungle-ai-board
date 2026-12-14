import { Link } from "react-router"
import { FileTextIcon } from "lucide-react"

type PostRef = { post_id: number; title: string }

/** 답변 아래의 "참고 게시글" 목록. 누르면 그 게시글로 이동한다. */
export function PostLinks({
  posts,
  title = "참고 게시글",
}: {
  posts: PostRef[]
  title?: string
}) {
  if (posts.length === 0) return null
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-medium">{title}</h2>
      <ul className="flex flex-col gap-1">
        {posts.map((post) => (
          <li key={post.post_id}>
            <Link
              to={`/posts/${post.post_id}`}
              className="inline-flex items-center gap-2 text-sm underline-offset-4 hover:underline"
            >
              <FileTextIcon className="size-4 shrink-0 text-muted-foreground" />
              <span className="text-muted-foreground">#{post.post_id}</span>
              {post.title}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}
