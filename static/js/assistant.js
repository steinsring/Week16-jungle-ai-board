"use strict";

(() => {
    const form = document.querySelector("#assistant-form");
    const answer = document.querySelector("#answer");
    const references = document.querySelector("#references");
    const badge = document.querySelector("#request-type");
    const tools = document.querySelector("#used-tools");
    const tabs = [...document.querySelectorAll("[data-mode]")];
    const submit = form.querySelector("button[type=submit]");
    let mode = "rag";

    function select(tab) {
        mode = tab.dataset.mode;
        for (const item of tabs) {
            const selected = item === tab;
            item.setAttribute("aria-selected", String(selected));
            item.tabIndex = selected ? 0 : -1;
        }
        document.querySelector("#assistant-panel").setAttribute("aria-labelledby", tab.id);
        submit.textContent = mode === "agent" ? "Agent 실행" : "질문하기";
        badge.hidden = true;
        tools.hidden = true;
        tools.replaceChildren();
        references.replaceChildren();
        answer.textContent = "질문을 입력하면 이곳에 답변이 표시됩니다.";
    }
    for (const tab of tabs) {
        tab.addEventListener("click", () => select(tab));
        tab.addEventListener("keydown", event => {
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            const next = event.key === "Home" ? tabs[0] : event.key === "End" ? tabs.at(-1) : tabs[(tabs.indexOf(tab) + 1) % tabs.length];
            if (!next.disabled) { select(next); next.focus(); }
        });
    }
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const question = form.elements.question.value.trim();
        if (!question) {
            answer.textContent = "질문을 입력해 주세요.";
            return;
        }
        submit.disabled = true;
        tabs.forEach(tab => { tab.disabled = true; });
        form.setAttribute("aria-busy", "true");
        badge.hidden = true;
        tools.hidden = true;
        tools.replaceChildren();
        answer.textContent = "게시판에서 관련 근거를 찾고 있습니다.";
        references.replaceChildren();
        try {
            const agent = mode === "agent";
            const result = await Board.request(agent ? "/api/agent/run" : "/api/rag/ask", agent ? { prompt: question } : { question });
            answer.textContent = result.answer;
            Board.references(references, agent ? result.related_posts : result.sources);
            if (agent) {
                badge.textContent = result.request_type;
                badge.hidden = false;
                tools.replaceChildren(Board.toolChips(result.used_tools));
                tools.hidden = false;
            }
        } catch (error) {
            answer.textContent = error.message;
            references.append(Board.element("p", "muted", "답변을 가져오지 못했습니다. 잠시 후 다시 질문해 주세요."));
        } finally {
            submit.disabled = false;
            tabs.forEach(tab => { tab.disabled = false; });
            form.removeAttribute("aria-busy");
        }
    });
})();
