import { $, api, author, el, icon, references, run, show, tags } from "./ui.js";
import { board, turn } from "./board.js";

const post = await api("/api/post/" + location.pathname.split("/")[2]);
show("post", post.title);
$("#post-header").append(
  el("div", "number", "질문 #" + post.id),
  el("h1", "", post.title),
  author(post, true),
  tags(post.tags),
);
$("#body").textContent = post.body;
if (post.fen) {
  const caption =
    turn(post.fen) +
    (post.played_move_uci ? " · 실제 수 " + post.played_move_uci : "");
  $("#position").append(
    el("strong", "", caption),
    board(post.fen, post.played_move_uci),
    el(
      "details",
      "",
      el("summary", "", "시작 FEN 보기"),
      el("code", "", post.fen),
    ),
  );
}

function line(label, { score, pv_uci }) {
  const sign = score.value > 0 ? "+" : "";
  const evaluation =
    score.unit === "cp"
      ? sign + (score.value / 100).toFixed(2)
      : sign + score.value + "수 메이트";
  return el(
    "div",
    "variation",
    el("strong", "", label + " " + pv_uci[0] + " · " + evaluation),
    el("code", "", pv_uci.join(" → ")),
  );
}

function analysisResult({ feedback, engine, references: refs, cached }) {
  const result = el(
    "section",
    "",
    el("h3", "", cached ? "저장된 AI 분석" : "AI 분석"),
    el("p", "prose", feedback.summary),
  );
  if (engine) {
    const player = engine.perspective === "white" ? "백" : "흑";
    const engineResult = el(
      "section",
      "engine",
      el("h3", "", "Stockfish · " + player + " 기준 · 깊이 " + engine.depth),
      el(
        "p",
        "hint",
        "양수는 " +
          player +
          "에게 유리하고 음수는 상대에게 유리합니다. 1.00은 폰 한 개에 해당합니다.",
      ),
      line("추천 수", engine.best_line),
    );
    if (engine.played_line)
      engineResult.append(line("실제 수", engine.played_line));
    result.append(engineResult);
  }
  for (const [key, name] of [
    ["move_intention", "수의 의도"],
    ["weakness", "주의할 점"],
    ["recommendation", "추천하는 방향"],
    ["lesson", "기억할 점"],
  ]) {
    if (feedback[key])
      result.append(el("h3", "", name), el("p", "prose", feedback[key]));
  }
  result.append(references(refs));
  return result;
}

function summaryResult({ summary, key_points, comment_count }) {
  const result = el(
    "section",
    "",
    el("h3", "", "본문과 댓글 " + comment_count + "개 요약"),
    el("p", "prose", summary),
  );
  if (key_points.length)
    result.append(
      el("ul", "", ...key_points.map((point) => el("li", "", point))),
    );
  return result;
}

function expandable(button, action, render) {
  const panel = $("#" + action),
    error = $("#" + action + "-error");
  const label = button.textContent.trim();
  let revision = 0;
  function toggle(open) {
    button.setAttribute("aria-expanded", String(open));
    button.replaceChildren(icon("spark"), label + (open ? " 접기" : ""));
    panel.hidden = !open;
  }
  button.onclick = async () => {
    if (!panel.hidden) return toggle(false);
    const version = revision;
    await run(button, error, async () => {
      const data = await api("/api/posts/" + post.id + "/" + action, null);
      if (version === revision) panel.replaceChildren(render(data));
    });
    if (version === revision && !error.textContent) toggle(true);
  };
  return () => {
    revision++;
    panel.replaceChildren();
    error.textContent = "";
    toggle(false);
  };
}

if (post.has_analysis) $("#analyze").append(" 보기");
expandable($("#analyze"), "analysis", analysisResult);
const resetSummary = expandable($("#summarize"), "summary", summaryResult);

function addReply(comment) {
  $("#replies").append(
    el(
      "article",
      "reply",
      author(comment, true),
      el("p", "prose", comment.body),
    ),
  );
  $("#comment-count").textContent = $("#replies").childElementCount;
}
$("#comment-count").textContent = "0";
post.comments.forEach(addReply);

const form = $("#comment");
form.onsubmit = (event) => {
  event.preventDefault();
  run($("#comment button"), $("#comment-error"), async () => {
    const reply = await api("/api/posts/" + post.id + "/comments", {
      author: form.elements.author.value.trim(),
      body: form.elements.body.value.trim(),
    });
    addReply(reply);
    form.elements.body.value = "";
    resetSummary();
  });
};
if (location.hash === "#comments") $("#comments").scrollIntoView();
