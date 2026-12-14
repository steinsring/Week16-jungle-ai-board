export const $ = (selector) => document.querySelector(selector);

export function show(page, title) {
  document.title = title + " · WhyBlunder";
  $("main").replaceChildren($("#" + page).content.cloneNode(true));
}

export function el(tag, cls = "", ...children) {
  const node = document.createElement(tag);
  node.className = cls;
  node.append(...children);
  return node;
}

export function icon(name, sprites = "icons") {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", "/static/" + sprites + ".svg#" + name);
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

export function link(url, cls, ...children) {
  const a = el("a", cls, ...children);
  a.href = url;
  return a;
}

export async function api(url, payload) {
  let response, result;
  try {
    response = await fetch(
      url,
      payload === undefined
        ? {}
        : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: payload === null ? undefined : JSON.stringify(payload),
          },
    );
    result = await response.json();
  } catch {
    throw new Error("서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.");
  }
  if (!response.ok || !result.success)
    throw new Error(result.error?.message || "요청을 처리하지 못했습니다.");
  return result.data;
}

export function tags(names) {
  return el(
    "div",
    "tags",
    ...names.map((name) =>
      link("/?tag=" + encodeURIComponent(name), "tag", name),
    ),
  );
}

export function author(item, withTime = false) {
  const date = new Date(item.created_at);
  const time = el(
    "time",
    "",
    date.toLocaleString("ko-KR", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
    }),
  );
  time.dateTime = item.created_at;
  time.title = date.toLocaleString("ko-KR");
  const meta = el("div", "meta", el("span", "", item.author), time);
  if (item.is_sample) meta.append(el("span", "sample", "AI 생성 샘플"));
  return meta;
}

export function references(refs) {
  const group = el("section", "references", el("h3", "", "참고 게시글"));
  if (!refs.length) group.append(el("p", "hint", "참고한 게시글이 없습니다."));
  for (const ref of refs) {
    group.append(
      link(
        "/posts/" + ref.post_id,
        "",
        el("b", "", "#" + ref.post_id),
        ref.title,
      ),
    );
  }
  return group;
}

// Keep the label and error region accessible while preventing duplicate submissions.
export async function run(button, error, action) {
  if (button.disabled) return;
  const label = [...button.childNodes];
  button.disabled = true;
  button.textContent = "처리 중…";
  error.textContent = "";
  try {
    await action();
  } catch (e) {
    error.textContent = e.message;
  } finally {
    button.disabled = false;
    button.replaceChildren(...label);
  }
}
