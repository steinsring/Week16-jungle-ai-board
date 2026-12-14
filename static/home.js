import { $, api, author, el, icon, link, show, tags } from "./ui.js";

show("home", "체스 질문 게시판");
const params = new URLSearchParams(location.search);
const keyword = params.get("keyword") || "";
const tag = params.get("tag") || "";
const unanswered = params.get("unanswered") === "1";

function url(changes) {
  const next = new URLSearchParams(params);
  next.delete("page");
  for (const [key, value] of Object.entries(changes)) {
    if (value) next.set(key, value);
    else next.delete(key);
  }
  return "/" + (next.size ? "?" + next : "");
}

const search = $(".search");
search.elements.keyword.value = keyword;
search.onsubmit = (event) => {
  event.preventDefault();
  location.href = url({ keyword: search.elements.keyword.value.trim() });
};
$("#unanswered").checked = unanswered;
$("#unanswered").onchange = () =>
  (location.href = url({ unanswered: unanswered ? null : 1 }));
const filter = $("#tag-filter");
const tagForm = $(".popover");
tagForm.elements.tag.value = tag;
tagForm.onsubmit = (event) => {
  event.preventDefault();
  location.href = url({ tag: tagForm.elements.tag.value.trim() });
};
document.addEventListener("click", (event) => {
  if (!filter.contains(event.target)) filter.open = false;
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && filter.open) {
    filter.open = false;
    filter.querySelector("summary").focus();
  }
});

if (keyword || tag || unanswered) {
  $("#list-title").firstChild.textContent = "검색 결과 ";
  for (const [key, label] of [
    ["keyword", keyword],
    ["tag", tag],
  ]) {
    if (label) {
      const remove = link(
        url({ [key]: null }),
        "tag",
        (key === "tag" ? "#" : "") + label,
        icon("close"),
      );
      remove.title = "필터 해제";
      $("#selected").append(remove);
    }
  }
  $("#selected").append(link("/", "reset", "필터 초기화"));
}

function question(item) {
  const title = link("/posts/" + item.id, "question-title", item.title);
  const heading = el("h3", "", title);
  if (item.has_position) {
    const attachment = el("span", "has-board", icon("board"));
    attachment.title = "체스 포지션 첨부";
    heading.append(attachment);
  }
  const chips = tags(item.tags);
  for (const chip of chips.children) chip.href = url({ tag: chip.textContent });
  const details = el("div", "question-info", heading, chips);
  const count = link(
    "/posts/" + item.id + "#comments",
    "count",
    icon("comment"),
    String(item.comment_count),
  );
  count.setAttribute("aria-label", "댓글 " + item.comment_count + "개");
  const piece = "nbqrpk"[item.id % 6];
  const avatar = el("div", "avatar " + piece, icon(piece, "pieces"));
  return el("article", "question", avatar, details, author(item), count);
}

function paginate({ page, total_pages }) {
  if (total_pages < 2) return;
  const pages = $(".pages");
  function add(n, content, label) {
    const a = link(url({ page: n }), "", content);
    if (label) a.setAttribute("aria-label", label);
    if (n === page) a.setAttribute("aria-current", "page");
    pages.append(a);
  }
  if (page > 1) add(page - 1, icon("back"), "이전 페이지");
  const start = Math.max(1, Math.min(page - 2, total_pages - 4));
  for (let n = start; n <= Math.min(total_pages, start + 4); n++) add(n, n);
  if (page < total_pages) add(page + 1, icon("next"), "다음 페이지");
}

try {
  const { items, pagination } = await api("/api/post?" + params);
  $("#total").textContent = pagination.total_items.toLocaleString();
  $("#list").replaceChildren(...items.map(question));
  if (!items.length)
    $("#list").append(
      el(
        "div",
        "empty",
        el("p", "", "표시할 질문이 없습니다."),
        link("/ask", "button", "질문하기"),
      ),
    );
  const names = new Set(items.flatMap((item) => item.tags));
  for (const name of names)
    $(".popover .tags").append(link(url({ tag: name }), "tag", name));
  paginate(pagination);
} catch (error) {
  $("#list").replaceChildren(el("p", "empty error", error.message));
}
