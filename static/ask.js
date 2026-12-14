import { $, api, el, run, show } from "./ui.js";
import { positionEditor } from "./board.js";

show("ask", "질문하기");
const form = $("#write");
const fields = form.elements;
const position = positionEditor();
const getTags = () =>
  $("#tags")
    .value.split(",")
    .map((tag) => tag.trim())
    .filter(Boolean);

$("#suggest").onclick = () => {
  const output = $("#suggest-status");
  const candidates = $("#candidates");
  candidates.replaceChildren();
  run($("#suggest"), output, async () => {
    const title = fields.title.value.trim(),
      body = fields.body.value.trim();
    if (!title || !body) throw new Error("제목과 내용을 먼저 입력해 주세요.");
    const { suggested_tags } = await api("/api/tags/suggest", { title, body });
    output.textContent = suggested_tags.length
      ? "추가할 태그를 선택하세요."
      : "추천할 태그가 없습니다.";
    for (const tag of suggested_tags) {
      const button = el("button", "tag", "+ " + tag);
      button.type = "button";
      button.onclick = () => {
        const existing = getTags();
        if (!existing.some((item) => item.toLowerCase() === tag.toLowerCase()))
          $("#tags").value = [...existing, tag].join(", ");
        button.remove();
        if (!candidates.childElementCount) output.textContent = "";
      };
      candidates.append(button);
    }
  });
};

form.onsubmit = (event) => {
  event.preventDefault();
  run($("#write [type=submit]"), $("#submit-error"), async () => {
    const { id } = await api("/api/posts", {
      title: fields.title.value.trim(),
      body: fields.body.value.trim(),
      author: fields.author.value.trim(),
      tags: getTags(),
      ...position(),
    });
    location.assign("/posts/" + id);
  });
};
