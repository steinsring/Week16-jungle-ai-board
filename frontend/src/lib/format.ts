const dateTime = new Intl.DateTimeFormat("ko-KR", {
  dateStyle: "medium",
  timeStyle: "short",
})

export function formatDateTime(iso: string): string {
  return dateTime.format(new Date(iso))
}

const AUTHOR_KEY = "board.author"

/** 마지막으로 쓴 작성자 이름을 기억해 다음 입력의 기본값으로 쓴다. */
export const savedAuthor = {
  get: () => localStorage.getItem(AUTHOR_KEY) ?? "",
  set: (name: string) => localStorage.setItem(AUTHOR_KEY, name),
}

/** "RAG, embedding #chunking" 같은 입력을 태그 배열로 바꾼다. 정규화는 서버가 한 번 더 한다. */
export function parseTags(input: string): string[] {
  return input
    .split(/[,\s]+/)
    .map((t) => t.replace(/^#/, "").trim())
    .filter(Boolean)
}
