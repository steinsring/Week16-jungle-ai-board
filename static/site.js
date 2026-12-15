function readSaved(key) {
    try {
        const items = JSON.parse(localStorage.getItem(key));
        if (Array.isArray(items)) return items.filter(item => typeof item === "string");
    } catch {}
    return [];
}

function remember(key, value) {
    try {
        localStorage.setItem(key, value);
    } catch {
        // The current page can still be used when browser storage is disabled.
    }
}

const themeButton = document.querySelector("[data-theme-switch]");
themeButton.addEventListener("click", () => {
    const root = document.documentElement;
    root.dataset.theme = root.dataset.theme === "light" ? "dark" : "light";
    remember("jungle-theme", root.dataset.theme);
});

for (const dialog of document.querySelectorAll("dialog")) {
    dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", event => {
        if (event.target !== dialog) return;
        const rect = dialog.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right ||
            event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    });
}

const videoDialog = document.querySelector("[data-player]");
if (videoDialog) {
    const content = videoDialog.querySelector("[data-player-content]");
    let request;
    videoDialog.addEventListener("close", () => {
        request?.abort();
        content.replaceChildren();
    });
    for (const button of document.querySelectorAll("[data-play]")) {
        button.addEventListener("click", async () => {
            const {title, artist} = button.closest("[data-title]").dataset;
            videoDialog.querySelector("h2").textContent = [title, artist].filter(Boolean).join(" · ");
            const figure = videoPlaceholder();
            preparePitchPanel(figure);
            content.replaceChildren(figure);
            videoDialog.showModal();
            request = new AbortController();
            const {signal} = request;
            try {
                const response = await fetch(button.dataset.play + "?tracks=1", {signal});
                const data = await response.json();
                if (signal.aborted) return;
                if (!response.ok) throw new Error();
                if (!/^[A-Za-z0-9_-]{11}$/.test(data.video_id)) {
                    showVideoFailure(figure, "이 곡에는 연결된 YouTube 영상이 없어요.");
                    return;
                }
                mountSongVideo(figure, data.video_id, title, null, true, data.performance, signal);
            } catch (error) {
                if (error.name !== "AbortError") showVideoFailure(figure, "지금은 영상을 가져올 수 없어요. 잠시 후 다시 시도해 주세요.");
            }
        });
    }
}

const historyDialog = document.querySelector("[data-history-dialog]");
const questionKey = "jungle-questions";

function rememberQuestion(question) {
    const previous = readSaved(questionKey).filter(item => item !== question);
    remember(questionKey, JSON.stringify([question, ...previous].slice(0, 10)));
}

function useQuestion(question) {
    if (askForm?.getAttribute("aria-busy") === "true") return;
    if (!songQuestion || askForm.dataset.subject) {
        const url = new URL(historyDialog.dataset.chatUrl, location.origin);
        url.hash = "ask=" + encodeURIComponent(question);
        location.assign(url);
        return;
    }
    songQuestion.value = question;
    songQuestion.dispatchEvent(new Event("input"));
    songQuestion.focus();
    songQuestion.form.requestSubmit();
}

if (historyDialog) {
    const items = historyDialog.querySelector("[data-history-list]");
    const clear = historyDialog.querySelector("[data-clear-history]");
    document.querySelector("[data-history]").addEventListener("click", () => {
        items.replaceChildren();
        const questions = readSaved(questionKey);
        if (!questions.length) appendText(items, "li", "아직 질문 기록이 없어요.", "muted");
        clear.hidden = !questions.length;
        for (const question of questions) {
            const row = document.createElement("li");
            const button = appendText(row, "button", question);
            button.addEventListener("click", () => {
                historyDialog.close();
                useQuestion(question);
            });
            items.append(row);
        }
        historyDialog.showModal();
    });
    clear.addEventListener("click", () => {
        remember(questionKey, "[]");
        historyDialog.close();
    });
}

for (const button of document.querySelectorAll("[data-example]")) {
    button.addEventListener("click", () => useQuestion(button.dataset.example));
}

if (askForm?.hasAttribute("data-chat") && songQuestion && location.hash.startsWith("#ask=")) {
    const question = new URLSearchParams(location.hash.slice(1)).get("ask");
    history.replaceState(null, "", location.pathname + location.search);
    songQuestion.value = question.slice(0, songQuestion.maxLength);
    songQuestion.dispatchEvent(new Event("input"));
    songQuestion.focus();
}
