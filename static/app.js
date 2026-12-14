import { $, el, link } from "./ui.js";

const path = location.pathname;
$(path === "/assistant" ? "#assistant" : "#questions").setAttribute(
  "aria-current",
  "page",
);

try {
  if (path === "/") await import("./home.js");
  if (path === "/ask") await import("./ask.js");
  if (path.startsWith("/posts/")) await import("./post.js");
  if (path === "/assistant") await import("./assistant.js");
} catch (error) {
  $("main").replaceChildren(
    el(
      "div",
      "panel empty",
      el("p", "error", error.message),
      link("/", "button", "질문 목록으로"),
    ),
  );
}
