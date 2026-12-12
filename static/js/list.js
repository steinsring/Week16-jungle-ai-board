"use strict";

(() => {
    const form = document.querySelector("#search-form");
    const search = document.querySelector("#q");
    const filters = document.querySelector("#tag-filters");
    const grid = document.querySelector("#post-grid");
    const status = document.querySelector("#list-status");
    let selectedTag = "";
    let requestNumber = 0;

    function renderFilters(tags) {
        filters.replaceChildren(...["", ...tags].map(tag => {
            const button = Board.element("button", "tag-filter", tag || "전체");
            button.type = "button";
            button.setAttribute("aria-pressed", String(selectedTag === tag));
            button.addEventListener("click", () => { selectedTag = tag; load(true); });
            return button;
        }));
    }

    function card(post) {
        const link = Board.element("a", "card");
        link.href = `/posts/${encodeURIComponent(post.id)}`;
        const body = Board.element("div", "card-body");
        body.append(Board.element("h3", "card-title", post.title), Board.element("p", "card-preview", post.body));
        const tags = Board.element("div", "card-tags");
        Board.tags(tags, post.tags);
        body.append(tags);
        const footer = Board.element("footer", "card-footer");
        const author = Board.element("div");
        const time = Board.element("time", "", post.created_at.slice(0, 10).replaceAll("-", "."));
        time.dateTime = post.created_at;
        author.append(Board.element("strong", "", post.author), time);
        footer.append(author, Board.element("span", "", `댓글 ${post.comments.length}`));
        link.append(body, footer);
        return link;
    }

    async function load(updateHistory = false) {
        const currentRequest = ++requestNumber;
        const params = new URLSearchParams();
        if (search.value.trim()) params.set("q", search.value.trim());
        if (selectedTag) params.set("tag", selectedTag);
        if (updateHistory) history.pushState(null, "", params.size ? `/?${params}` : "/");
        status.hidden = false;
        status.textContent = "게시글을 불러오는 중입니다.";
        grid.replaceChildren();
        document.querySelector("#post-count").textContent = "";
        try {
            const result = await Board.request(`/api/posts?${params}`);
            if (currentRequest !== requestNumber) return;
            renderFilters(result.tags);
            grid.replaceChildren(...result.posts.map(card));
            document.querySelector("#post-count").textContent = `${result.total}개의 글 · 최신순`;
            status.hidden = result.total > 0;
            status.textContent = "검색 결과가 없습니다. 다른 검색어나 태그를 선택해 보세요.";
        } catch (error) {
            if (currentRequest !== requestNumber) return;
            status.textContent = error.message;
        }
    }

    function restore() {
        const params = new URLSearchParams(location.search);
        search.value = params.get("q") || "";
        selectedTag = params.get("tag") || "";
        load();
    }
    form.addEventListener("submit", event => { event.preventDefault(); load(true); });
    window.addEventListener("popstate", restore);
    restore();
})();
