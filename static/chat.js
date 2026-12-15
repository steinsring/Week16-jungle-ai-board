(() => {
    const dialogue = document.querySelector(".dialogue");
    const welcome = document.querySelector(".chat-welcome");
    const turns = document.querySelector(".turns");
    const icons = document.querySelector("#reply-icons").content.children;
    const results = output.querySelector("[data-results]");
    const media = output.querySelector(".music-info");
    const toggle = output.querySelector(".panel-toggle");
    const send = askForm.querySelector("button[type=submit]");
    const stop = askForm.querySelector(".stop");
    const earlier = output.querySelector("[data-earlier]");
    let request, active, selection;
    let context = [];
    let posts = [];
    let ranked = [];
    output.addEventListener("songselected", ({detail}) => {
        selection = detail;
        setTrack(ranked.find(song => song.id === detail.id) || detail);
    });
    // Keep the selected exchange in view when switching between columns and a stack.
    let width = dialogue.clientWidth;
    new ResizeObserver(() => {
        if (width === dialogue.clientWidth) return;
        width = dialogue.clientWidth;
        const turn = active?.closest(".chat-turn");
        if (turn && !request) {
            dialogue.scrollTop += turn.getBoundingClientRect().top - dialogue.getBoundingClientRect().top;
        }
    }).observe(dialogue);

    function expand(open) {
        output.classList.toggle("folded", !open);
        toggle.setAttribute("aria-expanded", String(open));
        toggle.setAttribute("aria-label", open ? "곡 자료 접기" : "곡 자료 펼치기");
    }
    toggle.addEventListener("click", () => expand(output.classList.contains("folded")));

    function setTrack(song) {
        const bar = output.querySelector(".studio-bar");
        const info = bar.querySelector("[data-detail]");
        bar.querySelector("[data-now-title]").textContent = song?.title || "곡 자료";
        bar.querySelector("[data-now-artist]").textContent = song?.artist || "";
        info.hidden = !song;
        if (!song) info.removeAttribute("href");
        else info.href = output.dataset.detailUrl.replace("SOURCE_ID", encodeURIComponent(song.id));
    }

    function showTrack(data, button) {
        earlier.hidden = true;
        expand(true);
        media.scrollTop = 0;
        if (active && active === button) return;
        active?.setAttribute("aria-pressed", "false");
        active = button;
        active?.setAttribute("aria-pressed", "true");
        const [winner, ...rest] = data.song_scores || [];
        const song = winner || data.sources[0];
        selection = song;
        setTrack(song);
        output.hidden = false;
        results.hidden = false;
        results.replaceChildren();
        const exact = ["score_section", "score_progression", "song_catalog"].includes(data.mode);
        ranked = data.song_scores || [];
        const refs = renderReferences(results, data, rest, exact);
        for (const link of refs.querySelectorAll("a")) {
            link.target = "_blank";
            link.rel = "noopener";
        }
    }

    function reset() {
        request?.abort();
        earlier.hidden = true;
        request = null;
        setBusy(false);
        active = null;
        selection = null;
        context = [];
        posts = [];
        ranked = [];
        turns.replaceChildren();
        welcome.hidden = false;
        results.replaceChildren();
        results.hidden = true;
        output.hidden = true;
        media.scrollTop = dialogue.scrollTop = 0;
        setTrack(null);
        expand(true);
        clearInput();
    }
    document.querySelector("[data-reset]").addEventListener("click", reset);
    function setBusy(busy) {
        askForm.setAttribute("aria-busy", String(busy));
        send.hidden = busy;
        stop.hidden = !busy;
        for (const button of document.querySelectorAll("[data-example], .chat-choices button")) {
            button.disabled = busy;
        }
    }
    function clearInput() {
        songQuestion.value = "";
        songQuestion.dispatchEvent(new Event("input"));
    }
    function boardReply(reply, data) {
        posts = data.sources.map(p => p.id).slice(0, 10);
        if (data.recommended_title) appendText(reply, "p", "추천 제목 · " + data.recommended_title);
        if (data.recommended_tags?.length) appendText(reply, "p", "추천 태그 · " + data.recommended_tags.join(", "));
        if (data.outline?.length) {
            const list = appendText(reply, "ol", "");
            for (const item of data.outline) appendText(list, "li", item);
        }
        if (data.draft_body) {
            const write = appendText(reply, "button", "초안으로 글 쓰기", "clip-link");
            write.addEventListener("click", () => {
                const draft = {title: data.recommended_title || "", tags: data.recommended_tags || [], body: data.draft_body};
                sessionStorage.setItem("boardDraft", JSON.stringify(draft));
                window.location.assign(askForm.dataset.writeUrl + "#draft");
            });
        }
        if (posts.length) appendText(reply, "h4", "참고 게시글");
        for (const post of data.sources) {
            const card = appendText(reply, "div", "", "chat-post chat-choices");
            const link = appendText(card, "a", post.title);
            link.href = askForm.dataset.postUrl.replace("POST_ID", encodeURIComponent(post.id));
            link.target = "_blank";
            link.rel = "noopener";
            appendText(card, "small", post.id);
            if (data.intent === "duplicate") {
                const comment = appendText(card, "a", "댓글 쓰기", "clip-link");
                comment.href = link.href + "#add-comment";
                comment.target = "_blank";
                comment.rel = "noopener";
            }
            for (const [intent, label] of [["summary", "댓글 요약"], ["moderation", "댓글 점검"]]) {
                const button = appendText(card, "button", label, "clip-link");
                button.addEventListener("click", () => ask(post.title + " · " + label, context, intent, post.id));
            }
        }
        renderToolDetails(reply, data);
    }
    function renderReply(reply, question, data, previous) {
        renderAnswer(reply, data);
        if (data.kind === "conversation") return;
        if (data.kind === "board") {
            if (active) earlier.hidden = false;
            // A miss has no new referent. Keep the last answer and selection
            // available even after several attempts to ask about its comments.
            if (!data.sources.length && ["board_qa", "summary"].includes(data.intent)) {
                renderToolDetails(reply, data);
                return;
            }
            context = [...previous.slice(-1), {question, answer: data.answer.slice(0, 1000), songs: []}];
            boardReply(reply, data);
            return;
        }
        posts = [];
        const songs = data.song_scores?.slice(0, 8).map(s => s.id) || [];
        const source = data.song_scores?.[0] || data.sources?.[0];
        if (!songs.length && source) songs.push(source.id);
        const pair = data.comparison?.pairs?.[0];
        const comparison = pair && {kind: data.comparison.kind, pair: pair.map(s => s.id)};
        const recommendation = data.steps?.findLast(step =>
            step.tool === "search_song_recommendations" && step.ok && !step.insufficient)?.query;
        const history = [...previous.slice(-1), {question, answer: data.answer.slice(0, 1000), songs, comparison, recommendation}];
        context = history;
        if (source) {
            const label = pair ? pair.map(s => s.title).join(" ↔ ") : [source.title, source.artist].filter(Boolean).join(" · ");
            const button = appendText(reply, "button", label, "revisit");
            button.type = "button";
            button.prepend(icons[1].cloneNode(true));
            button.append(icons[2].cloneNode(true));
            button.title = "이 답변의 곡과 자료 보기";
            button.addEventListener("click", () => {
                context = history;
                posts = [];
                showTrack(data, button);
            });
            showTrack(data, button);
        } else if (active) {
            earlier.hidden = false;
        }
        if (data.question_options?.length) {
            const choices = appendText(reply, "div", "", "chat-choices");
            for (const option of data.question_options) {
                const button = appendText(choices, "button", option.label, "clip-link");
                button.addEventListener("click", () => ask(option.question, history));
            }
        }
        renderToolDetails(reply, data);
    }
    function listeningContext() {
        if (!selection?.id) return null;
        const current = results.querySelector(".comparison");
        const panel = current?.currentCard?.querySelector(".pitch-panel") || results.querySelector(".pitch-panel");
        const bar = panel?.querySelector(".pitch-header span")?.textContent.match(/^(\d+)마디$/);
        const part = panel?.querySelector(".part-picker")?.selectedOptions[0]?.textContent;
        return {song: selection.id, part, bar: bar ? Number(bar[1]) : undefined,
            pair: current?.currentPair?.map(s => s.id)};
    }

    async function ask(question, previous = context, intent, postId, payload) {
        if (request || !question) return;
        const controller = new AbortController();
        request = controller;
        rememberQuestion(question);
        welcome.hidden = true;
        setBusy(true);
        const turn = appendText(turns, "article", "", "chat-turn");
        appendText(turn, "p", question, "question-bubble");
        const response = appendText(turn, "div", "", "reply");
        response.append(icons[0].cloneNode(true));
        const body = appendText(response, "div", "", "reply-body");
        const wait = appendText(body, "span", "요청을 확인하고 있어요", "thinking");
        dialogue.scrollTop = dialogue.scrollHeight;
        try {
            // A retry refers to the original playback position and posts.
            payload ??= JSON.stringify({question, context: previous, listening: listeningContext(),
                task: intent, post_id: postId, posts});
            const res = await fetch(askForm.dataset.ragUrl, {
                method: "POST", headers: {"Content-Type": "application/json"},
                body: payload, signal: controller.signal,
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.error || "답변을 가져오지 못했어요.");
            if (request !== controller) return;
            const nearEnd = dialogue.scrollHeight - dialogue.clientHeight - dialogue.scrollTop < 48;
            wait.remove();
            renderReply(body, question, data, previous);
            if (nearEnd) {
                const top = turn.getBoundingClientRect().top - dialogue.getBoundingClientRect().top;
                dialogue.scrollTop += Math.max(0, top - 20);
            }
        } catch (error) {
            if (request !== controller) return;
            wait.remove();
            appendText(body, "p", controller.signal.aborted ? "응답을 중지했어요." : error.message, "muted");
            const retry = appendText(body, "button", "다시 질문하기", "clip-link");
            retry.addEventListener("click", () => ask(question, previous, intent, postId, payload));
        } finally {
            if (request === controller) {
                request = null;
                setBusy(false);
            }
        }
    }
    stop.addEventListener("click", () => request?.abort());
    askForm.addEventListener("submit", event => {
        event.preventDefault();
        const question = songQuestion.value.trim();
        if (request || !question) return;
        clearInput();
        void ask(question);
    });
})();
