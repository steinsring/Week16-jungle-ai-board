import { $, api, el, references, run, show } from "./ui.js";

show("helper", "AI 도우미");
const field = $("#message textarea");
for (const example of document.querySelectorAll(".examples button")) {
  example.onclick = () => {
    field.value = example.textContent.trim();
    field.focus();
  };
}

const statuses = {
  success: "성공",
  failed: "실패",
  blocked: "차단됨",
  limit_reached: "호출 한도 도달",
};
const answer = $("#answer");
$("#message").onsubmit = (event) => {
  event.preventDefault();
  run($("#message button"), $("#message-error"), async () => {
    const message = field.value.trim();
    if (!message) throw new Error("질문을 입력해 주세요.");
    answer.hidden = true;
    const result = await api("/api/agent/run", { message });
    const tools = el("section", "tool-log", el("h3", "", "사용한 도구"));
    for (const tool of result.tools_used) {
      const status = statuses[tool.status] || tool.status;
      tools.append(
        el(
          "div",
          "bar",
          el("code", "", tool.name),
          el(
            "span",
            tool.status === "success" ? "hint" : "error",
            status + " · " + tool.duration_ms + "ms",
          ),
        ),
      );
    }
    if (!result.tools_used.length)
      tools.append(el("p", "hint", "호출한 도구가 없습니다."));
    const title =
      result.status === "success"
        ? "답변"
        : "답변 · " + (statuses[result.status] || result.status);
    answer.replaceChildren(
      el("h2", "", title),
      el("p", "hint", message),
      el("p", "prose", result.answer),
      references(result.references),
      tools,
    );
    answer.hidden = false;
    answer.scrollIntoView({ block: "nearest" });
  });
};
