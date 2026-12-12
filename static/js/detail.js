"use strict";

(() => {
    const postId = document.querySelector("#detail-page").dataset.postId;
    const endpoint = `/api/posts/${encodeURIComponent(postId)}`;
    const status = document.querySelector("#detail-status");
    const content = document.querySelector("#detail-content");
    const form = document.querySelector("#comment-form");

    function renderComments(post) {
        document.querySelector("#comment-count").textContent = post.comments.length;
        const comments = post.comments.map(comment => {
            const item = Board.element("article", "comment-item");
            const header = Board.element("header");
            const time = Board.element("time", "", Board.date(comment.created_at));
            time.dateTime = comment.created_at;
            header.append(Board.element("strong", "", comment.author), time);
            item.append(header, Board.element("p", "", comment.body));
            return item;
        });
        document.querySelector("#comment-list").replaceChildren(...(comments.length ? comments : [Board.element("p", "state", "아직 댓글이 없습니다. 첫 의견을 남겨 주세요.")]));
    }

    async function load() {
        try {
            const { post } = await Board.request(endpoint);
            document.title = `${post.title} · Jungle AI Board`;
            document.querySelector("#post-title").textContent = post.title;
            document.querySelector("#post-body").textContent = post.body;
            const time = Board.element("time", "", Board.date(post.created_at));
            time.dateTime = post.created_at;
            document.querySelector("#post-meta").replaceChildren(Board.element("strong", "", post.author), time);
            Board.tags(document.querySelector("#post-tags"), post.tags, true);
            renderComments(post);
            status.hidden = true;
            content.hidden = false;
        } catch (error) {
            status.textContent = error.status === 404 ? "게시글을 찾을 수 없습니다. 목록에서 다른 글을 선택해 주세요." : error.message;
            content.hidden = true;
        }
    }

    form.addEventListener("submit", async event => {
        event.preventDefault();
        const button = form.querySelector("button[type=submit]");
        const message = document.querySelector("#comment-status");
        button.disabled = true;
        message.textContent = "";
        try {
            const result = await Board.request(`${endpoint}/comments`, {
                author: form.elements.author.value, body: form.elements.body.value,
            });
            renderComments(result.post);
            form.elements.body.value = "";
            message.textContent = "댓글이 등록되었습니다.";
        } catch (error) {
            message.textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });
    document.querySelector("#summarize-button").addEventListener("click", event => {
        Board.runAgent(event.currentTarget, document.querySelector("#summary-result"), {
            action: "summarize_thread", post_id: postId,
        });
    });
    load();
})();
