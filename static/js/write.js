"use strict";

(() => {
    const form = document.querySelector("#write-form");
    function draft() {
        return Object.fromEntries(new FormData(form));
    }
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const button = form.querySelector("button[type=submit]");
        const status = document.querySelector("#write-status");
        button.disabled = true;
        status.textContent = "";
        try {
            const { post } = await Board.request("/api/posts", draft());
            location.assign(`/posts/${encodeURIComponent(post.id)}`);
        } catch (error) {
            status.textContent = error.message;
            button.disabled = false;
        }
    });
    document.querySelector("#check-draft").addEventListener("click", event => {
        const { title, body, tags } = draft();
        Board.runAgent(event.currentTarget, document.querySelector("#draft-result"), {
            action: "check_draft", title, body, tags,
        }, (result, output) => {
            output.append(Board.element("h2", "review-heading", "초안 점검 결과"));
            output.append(Board.element("p", "ai-answer", result.answer));
            const review = result.draft_review;
            output.append(Board.element("strong", "duplicate-level", `중복 가능성 · ${review.duplicate_level}`));
            output.append(Board.element("p", "review-reason", review.duplicate_reason));
            output.append(Board.element("p", "review-recommendation", review.recommendation));
            output.append(Board.element("h3", "review-label", "관련 게시글"));
            const references = Board.element("div");
            Board.references(references, result.related_posts);
            output.append(references);
            output.append(Board.element("h3", "review-label", "개선 제목"));
            output.append(Board.element("p", "review-suggestion", review.improved_title || "개선 제목을 가져오지 못했습니다."));
            const applyTitle = Board.element("button", "button", "제목 적용");
            applyTitle.type = "button";
            applyTitle.disabled = !review.improved_title;
            applyTitle.addEventListener("click", () => { form.elements.title.value = review.improved_title; });
            output.append(applyTitle);
            output.append(Board.element("h3", "review-label", "추천 태그"));
            const tagList = Board.element("div", "post-tags review-tags");
            Board.tags(tagList, review.suggested_tags);
            const applyTags = Board.element("button", "button", "태그 적용");
            applyTags.type = "button";
            applyTags.disabled = !review.suggested_tags.length;
            applyTags.addEventListener("click", () => { form.elements.tags.value = review.suggested_tags.join(", "); });
            output.append(tagList, applyTags, Board.toolChips(result.used_tools));
        });
    });
})();
