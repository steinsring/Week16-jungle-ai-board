"use strict";

window.Board = {
    async request(url, payload) {
        const response = await fetch(url, payload === undefined ? {} : {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
        });
        const data = await response.json();
        // The Step 1 AI placeholder is an expected result, not a network failure.
        if (!response.ok && !(response.status === 501 && data.status === "not_implemented")) {
            const error = new Error(data.error || "요청을 처리하지 못했습니다. 다시 시도해 주세요.");
            error.status = response.status;
            throw error;
        }
        return data;
    },
    element(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    },
    date(value) {
        return value.replace("T", " ");
    },
    tags(container, tags, links = false) {
        container.replaceChildren(...tags.map(tag => {
            const node = Board.element(links ? "a" : "span", "tag", tag);
            if (links) node.href = `/?tag=${encodeURIComponent(tag)}`;
            return node;
        }));
    },
    toolChips(tools) {
        const wrapper = Board.element("div", "used-tools");
        wrapper.append(Board.element("span", "tools-label", "사용한 도구"));
        for (const tool of tools) wrapper.append(Board.element("span", "tool-chip", tool));
        return wrapper;
    },
    references(container, posts, emptyMessage = "참고할 만한 관련 게시글을 찾지 못했습니다.") {
        container.replaceChildren();
        if (!posts.length) {
            container.append(Board.element("p", "muted", emptyMessage));
            return;
        }
        const list = Board.element("ul", "reference-list");
        for (const post of posts) {
            const item = Board.element("li");
            const link = Board.element("a", "reference-link");
            link.href = `/posts/${encodeURIComponent(post.id)}`;
            link.append(Board.element("span", "reference-title", post.title));
            if (Number.isFinite(post.score)) {
                link.append(Board.element("span", "reference-score", `유사도 ${(post.score * 100).toFixed(1)}%`));
            }
            item.append(link);
            list.append(item);
        }
        container.append(list);
    },
    async runAgent(button, output, payload, render) {
        button.disabled = true;
        output.hidden = false;
        output.classList.add("agent-result");
        output.textContent = "게시판의 근거를 확인하고 있습니다.";
        try {
            const result = await Board.request("/api/agent/run", payload);
            output.replaceChildren();
            if (render) render(result, output);
            else output.append(Board.element("p", "ai-answer", result.answer), Board.toolChips(result.used_tools));
        } catch (error) {
            output.textContent = error.message;
        } finally {
            button.disabled = false;
        }
    },
    async ai(button, output, url, payload) {
        button.disabled = true;
        output.hidden = false;
        output.textContent = "요청 중입니다.";
        try {
            const result = await Board.request(url, payload);
            output.textContent = result.message;
        } catch (error) {
            output.textContent = error.message;
        } finally {
            button.disabled = false;
        }
    },
};
