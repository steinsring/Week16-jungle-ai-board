import { BrowserRouter, NavLink, Outlet, Route, Routes } from "react-router"
import { cn } from "@/lib/utils"

import { AssistantPage } from "@/pages/AssistantPage"
import { PostDetailPage } from "@/pages/PostDetailPage"
import { PostListPage } from "@/pages/PostListPage"
import { PostNewPage } from "@/pages/PostNewPage"

const NAV = [
  { to: "/", label: "게시판", end: true },
  { to: "/new", label: "글쓰기", end: false },
  { to: "/assistant", label: "AI 도우미", end: false },
]

function Layout() {
  return (
    <div className="min-h-svh bg-background">
      <header className="border-b">
        <div className="mx-auto flex h-14 max-w-5xl items-center gap-6 px-4">
          <NavLink to="/" className="font-heading font-semibold">
            정글 AI 게시판
          </NavLink>
          <nav className="flex gap-4 text-sm">
            {NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    "text-muted-foreground hover:text-foreground",
                    isActive && "font-medium text-foreground"
                  )
                }
              >
                {item.label}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  )
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<PostListPage />} />
          <Route path="posts/:postId" element={<PostDetailPage />} />
          <Route path="new" element={<PostNewPage />} />
          <Route path="assistant" element={<AssistantPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}

export default App
