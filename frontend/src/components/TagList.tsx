import { Badge } from "@/components/ui/badge"

export function TagList({ tags }: { tags: string[] }) {
  if (tags.length === 0) return null
  return (
    <ul className="flex flex-wrap gap-1">
      {tags.map((tag) => (
        <li key={tag}>
          <Badge variant="secondary">#{tag}</Badge>
        </li>
      ))}
    </ul>
  )
}
