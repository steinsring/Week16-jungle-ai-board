const form = document.querySelector("[data-board-form]");

if (form?.dataset.boardForm === "post" && location.hash === "#draft") {
    const draft = JSON.parse(sessionStorage.getItem("boardDraft") || "null");
    if (draft) {
        form.elements.title.value = draft.title;
        form.elements.tags.value = draft.tags.join(", ");
        form.elements.body.value = draft.body;
        sessionStorage.removeItem("boardDraft");
    }
}

if (form) {
    form.addEventListener("submit", async (event) => {
        event.preventDefault();

        const errorMessage = form.querySelector(".form-error");
        const submitButton = form.querySelector("button[type=submit]");
        const payload = Object.fromEntries(new FormData(form));
        const isPost = form.dataset.boardForm === "post";

        if (isPost) {
            payload.tags = payload.tags.split(",").map((tag) => tag.trim()).filter(Boolean);
        }

        errorMessage.textContent = "";
        submitButton.disabled = true;

        try {
            const response = await fetch(form.action, {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(payload),
            });
            const data = await response.json();

            if (!response.ok) {
                errorMessage.textContent = data.error || "저장하지 못했어요.";
            } else if (isPost) {
                window.location.assign(form.dataset.detailUrl.replace("POST_ID", data.id));
                return;
            } else {
                window.location.reload();
                return;
            }
        } catch {
            errorMessage.textContent = "요청을 완료하지 못했어요. 연결 상태를 확인해 주세요.";
        }

        submitButton.disabled = false;
    });
}

for (const button of document.querySelectorAll("[data-expand-lyrics]")) {
    const lyrics = button.previousElementSibling;
    if (lyrics.scrollHeight <= parseFloat(getComputedStyle(lyrics.firstElementChild).lineHeight) * 4 + 1) continue;
    button.hidden = false;
    function expand(open) {
        lyrics.classList.toggle("collapsed", !open);
        button.setAttribute("aria-expanded", String(open));
        button.textContent = open ? "접기" : "가사 더 보기";
    }
    button.addEventListener("click", () => expand(lyrics.classList.contains("collapsed")));
    expand(location.hash === "#lyrics");
    window.addEventListener("hashchange", () => {
        if (location.hash === "#lyrics") expand(true);
    });
}
