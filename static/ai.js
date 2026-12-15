const output = document.querySelector("[data-ai-output]");

function appendText(container, tag, value, className) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    element.textContent = value;
    container.append(element);
    return element;
}

async function fetchSongVideo(source, signal) {
    const url = output.dataset.videoUrl.replace("SOURCE_ID", encodeURIComponent(source.id));
    const position = source.clip ? "&clip=" + encodeURIComponent(JSON.stringify(source.clip)) : "";
    const response = await fetch(url + "?tracks=1" + position, {cache: "no-store", signal});
    if (!response.ok) throw new Error("영상 조회 실패");
    const {video_id: id, clip, performance} = await response.json();
    if (!/^[A-Za-z0-9_-]{11}$/.test(id)) throw new Error("연결된 영상 없음");
    return {id, clip, performance};
}

function connectSongVideos(sources, references) {
    const videoUrl = output.dataset.videoUrl;
    if (!videoUrl || !sources.some(s => s.playable !== false)) return;
    let request;
    const figure = videoPlaceholder();
    references.before(figure);
    const removed = new MutationObserver(() => {
        if (figure.isConnected) return;
        removed.disconnect();
        request?.abort();
    });
    removed.observe(output, {childList: true, subtree: true});
    const controls = new Map();
    const videos = new Map();
    const play = async (options, autoplay) => {
        request?.abort();
        request = new AbortController();
        const {signal} = request;
        figure.setAttribute("aria-busy", "true");
        figure.querySelector(".video-frame").replaceChildren();
        figure.querySelector("figcaption").replaceChildren();
        figure.querySelector(".pitch-panel")?.remove();
        for (const detail of references.querySelectorAll(".vocal-pattern")) detail.hidden = false;
        preparePitchPanel(figure);
        if (autoplay) figure.closest(".music-info")?.scrollTo({top: 0});
        for (const button of controls.values()) button.setAttribute("aria-pressed", "false");
        let unmapped;
        for (const source of options) {
            if (signal.aborted || !output.contains(references)) return;
            try {
                if (!videos.has(source)) {
                    const {id, clip, performance} = await fetchSongVideo(source, signal);
                    if (source.clip && !clip) {
                        unmapped ??= {id, source, performance};
                        continue;
                    }
                    videos.set(source, {id, clip, performance});
                }
                if (signal.aborted || !output.contains(references)) return;
                const {id, clip, performance} = videos.get(source);
                mountSongVideo(figure, id, source.title, clip, autoplay, performance, signal);
                output.dispatchEvent(new CustomEvent("songselected", {detail: source}));
                if (performance?.parts.some(part => part.id === performance.selected && ["vocal","vocals"].includes(part.instrument))) {
                    const preview = rows[sources.indexOf(source)].querySelector(".vocal-pattern");
                    if (preview) preview.hidden = true;
                }
                for (const [entry, button] of controls) button.setAttribute("aria-pressed", String(entry === source));
                return;
            } catch {
                if (signal.aborted) return;
            }
        }
        if (!signal.aborted && figure.isConnected) {
            if (unmapped) {
                const {id, source, performance} = unmapped;
                mountSongVideo(figure, id, source.title, null, false, performance, signal);
                figure.querySelector("figcaption").prepend("해당 마디의 영상 시점이 없어 처음부터 재생해요. ");
                output.dispatchEvent(new CustomEvent("songselected", {detail: source}));
                return;
            }
            showVideoFailure(figure, "영상을 불러오지 못했어요.", () => play(options, autoplay));
        }
    };
    const rows = references.querySelectorAll(".sources li");
    const locations = new Set();
    for (const [i, source] of sources.entries()) {
        if (source.playable === false || !source.clip || source.overview) continue;
        const location = JSON.stringify([source.id, source.clip]);
        if (locations.has(location)) continue;
        locations.add(location);
        const button = appendText(rows[i], "button", "구간 듣기", "clip-link");
        rows[i].querySelector(".note-evidence")?.before(button);
        button.type = "button";
        button.setAttribute("aria-label", source.title + " " + source.label + " 듣기");
        button.setAttribute("aria-pressed", "false");
        button.addEventListener("click", () => play([source], true));
        controls.set(source, button);
    }
    const candidates = [...controls.keys(), ...sources.filter(s => s.playable !== false && (!s.clip || s.overview))];
    void play(candidates, false);
}

function videoPlaceholder() {
    const figure = document.createElement("figure");
    figure.className = "song-video";
    figure.setAttribute("aria-busy", "true");
    figure.setAttribute("aria-label", "YouTube 영상");
    appendText(figure, "div", "", "video-frame");
    appendText(figure, "figcaption", "");
    return figure;
}

function showVideoFailure(figure, message, retry) {
    const panel = figure.querySelector(".pitch-panel");
    if (panel) panel.classList.add("unavailable");
    const frame = figure.querySelector(".video-frame");
    frame.replaceChildren();
    const notice = appendText(frame, "div", message, "video-notice");
    if (retry) {
        const button = appendText(notice, "button", "다시 시도", "clip-link");
        button.type = "button";
        button.addEventListener("click", retry, {once: true});
    }
    figure.setAttribute("aria-busy", "false");
}

function mountSongVideo(figure, id, title, clip, autoplay, performance, signal, observer) {
    const sync = !!performance?.parts?.length;
    const frame = figure.querySelector(".video-frame");
    const player = document.createElement("iframe");
    const start = clip ? Math.max(0, Math.floor(Math.round((clip.playback_start ?? clip.start) * 100) / 100)) : 0;
    const params = new URLSearchParams();
    if (clip) params.set("start", start);
    if (autoplay) params.set("autoplay", "1");
    if (sync || observer) {
        params.set("enablejsapi", "1");
        params.set("origin", location.origin);
    }
    player.src = `https://www.youtube-nocookie.com/embed/${id}${params.size ? "?" + params : ""}`;
    player.title = `${title} · YouTube 영상`;
    player.loading = observer ? "eager" : "lazy";
    player.referrerPolicy = "strict-origin-when-cross-origin";
    player.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
    player.allowFullscreen = true;
    player.addEventListener("load", () => {
        if (player.parentNode === frame) figure.setAttribute("aria-busy", "false");
    }, {once: true});
    frame.replaceChildren(player);
    const caption = figure.querySelector("figcaption");
    const link = appendText(caption, "a", `${title} · YouTube에서 보기`);
    link.title = link.textContent;
    link.href = `https://www.youtube.com/watch?v=${id}${clip ? `&t=${start}s` : ""}`;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    if (sync || observer) void followPerformance(player, preparePitchPanel(figure), performance, clip, signal, observer);
    if (!sync) {
        const panel = preparePitchPanel(figure);
        panel.classList.add("unavailable");
        panel.textContent = "이 영상에 맞춰 표시할 악보가 없어요.";
    }
}

function drumPattern({duration, window: interval, onsets, edition}) {
    const details = document.createElement("details");
    details.className = "note-evidence drum-pattern";
    appendText(details, "summary", "타격 패턴 보기");
    const hits = onsets.reduce((total, [, voices]) => total + voices.length, 0);
    appendText(details, "strong", interval + " 동안 " + hits + "타 · 타격 시점 " + onsets.length + "개");
    drawDrumGrid(details, onsets, duration, t => t.toFixed(2) + "초");
    appendText(details, "small", "같은 세로선의 점은 동시에 쳐요." + (edition ? " · " + edition : ""));
    return details;
}

function drawDrumGrid(details, onsets, duration, format) {
    const lanes = new Map();
    for (const [time, voices] of onsets) {
        for (const name of voices) {
            if (!lanes.has(name)) lanes.set(name, []);
            lanes.get(name).push(time);
        }
    }
    const grid = appendText(details, "div", "", "drum-grid");
    for (const [name, times] of lanes) {
        appendText(grid, "span", name);
        const track = appendText(grid, "span", "", "drum-lane");
        track.setAttribute("role", "img");
        track.setAttribute("aria-label", name + " 타격 시점 " + times.map(format).join(", "));
        for (const time of times) {
            const mark = appendText(track, "i", "");
            mark.style.left = (time / duration * 100) + "%";
            mark.title = name + " · " + format(time);
        }
        appendText(grid, "span", times.length + "타");
    }
}

function vocalPattern({duration, notes, edition}) {
    const details = document.createElement("details");
    details.className = "note-evidence vocal-pattern";
    appendText(details, "summary", "보컬 음정 흐름 보기");
    const pitches = notes.map(note => note[2]);
    const high = Math.max(...pitches);
    const low = Math.min(...pitches);
    const pitch = pitchName;
    const seconds = value => Number(value.toFixed(2)) + "초";
    appendText(details, "strong", "악보 기준 · " + seconds(duration) + " 동안 " + notes.length + "개 음");
    const grid = appendText(details, "div", "", "vocal-grid");
    const scale = appendText(grid, "div", "", "vocal-scale");
    appendText(scale, "span", pitch(high));
    if (high > low) appendText(scale, "span", pitch(low));
    const roll = appendText(grid, "div", "", "vocal-roll");
    roll.setAttribute("role", "img");
    roll.setAttribute("aria-label", notes.map(([start, length, midi]) =>
        seconds(start) + "에 " + pitch(midi) + " " + seconds(length)).join(", "));
    for (const [start, length, midi] of notes) {
        const mark = appendText(roll, "i", "");
        mark.style.left = (start / duration * 100) + "%";
        mark.style.width = (length / duration * 100) + "%";
        mark.style.top = (high === low ? 50 : 10 + (high - midi) / (high - low) * 80) + "%";
        mark.title = pitch(midi) + " · " + seconds(length) + " 유지";
    }
    appendText(details, "small", "막대가 길수록 음을 오래 유지해요." + (edition ? " · " + edition : ""));
    return details;
}

function noteDetails(bars) {
    const details = document.createElement("details");
    details.className = "note-evidence";
    appendText(details, "summary", "악보에서 시작 박 확인");
    for (const bar of bars) {
        appendText(details, "strong", bar.bar + "마디 · " + bar.meter + " · 음 " + bar.attacks + "개 · 시작 시점 " + bar.distinct_onsets + "개");
        const lanes = document.createElement("dl");
        for (const [name, beats] of Object.entries(bar.beats)) {
            appendText(lanes, "dt", name);
            appendText(lanes, "dd", beats.join(" · "));
        }
        details.append(lanes);
        if (bar.truncated) appendText(details, "small", "노트가 많아 일부만 표시했어요.");
    }
    return details;
}

function resultHeader(title) {
    output.replaceChildren();
    const header = document.createElement("div");
    header.className = "section-heading result-header";
    appendText(header, "h2", title);
    const close = appendText(header, "button", "×", "icon-button dismiss");
    close.type = "button";
    close.setAttribute("aria-label", "답변 닫기");
    close.addEventListener("click", () => {
        output.hidden = true;
        output.replaceChildren();
        if (songQuestion) songQuestion.focus();
    });
    output.append(header);
}

function showResult(data, draftForm) {
    resultHeader(draftForm ? "AI 점검 결과" : "AI 답변");
    const [winner, ...remainingSongs] = data.song_scores || [];
    const exactSearch = ["score_section", "score_progression", "song_catalog"].includes(data.mode);
    const content = document.createElement("div");
    content.className = "result-content";
    const message = document.createElement("div");
    content.append(message);
    output.append(content);
    if (winner) {
        const heading = appendText(message, "h3", exactSearch || !remainingSongs.length ? "" : "1위 ", "result-track");
        const link = appendText(heading, "a", [winner.title, winner.artist].filter(Boolean).join(" · "));
        link.href = output.dataset.detailUrl.replace("SOURCE_ID", encodeURIComponent(winner.id));
    }
    renderAnswer(message, data);

    if (data.question_options?.length && askForm) {
        const choices = document.createElement("div");
        choices.className = "actions";
        for (const option of data.question_options) {
            const button = appendText(choices, "button", option.label, "button secondary");
            button.type = "button";
            button.addEventListener("click", () => {
                askForm.elements.question.value = option.question;
                askForm.elements.question.dispatchEvent(new Event("input"));
                void runAi(askForm.dataset.ragUrl, {question: option.question}, button);
            });
        }
        message.append(choices);
    }

    if (data.recommended_title) {
        appendText(message, "p", "추천 제목 · " + data.recommended_title, "suggestion");
    }
    if (data.recommended_tags?.length) {
        appendText(message, "p", "추천 태그 · " + data.recommended_tags.join(", "), "suggestion");
    }
    if (data.outline?.length) {
        appendText(message, "p", "본문 구성 · " + data.outline.join(" → "), "suggestion");
    }
    if (draftForm && (data.recommended_title || data.recommended_tags?.length)) {
        const apply = appendText(message, "button", "추천 제목·태그 적용", "button secondary");
        apply.type = "button";
        apply.addEventListener("click", () => {
            if (data.recommended_title) draftForm.elements.title.value = data.recommended_title;
            if (data.recommended_tags?.length) draftForm.elements.tags.value = data.recommended_tags.join(", ");
            apply.textContent = "추천 적용 완료";
        });
    }
    renderReferences(content, data, remainingSongs, exactSearch);
    renderToolDetails(output, data);
}

function renderAnswer(message, data) {
    const answer = appendText(message, "div", data.answer, "ai-answer");
    if (typeof data.answer_html === "string") answer.innerHTML = data.answer_html;
    else answer.classList.add("body-text");
}

function renderReferences(content, data, remainingSongs, exactSearch) {
    if (data.comparison?.pairs?.length && output.dataset.videoUrl) return renderComparison(content, data);
    const references = document.createElement("div");
    references.className = "result-references";
    if (data.sources?.length || remainingSongs.length) content.append(references);
    if (data.sources?.length) {
        appendText(references, "h3", output.dataset.sourceHeading || "참고 게시글");
        const list = document.createElement("ul");
        list.className = "sources";
        const songScores = new Map((data.song_scores || []).map(song => [song.id, song.scores]));
        for (const source of data.sources) {
            const item = document.createElement("li");
            const link = appendText(item, "a", source.title);
            link.href = output.dataset.detailUrl.replace("SOURCE_ID", encodeURIComponent(source.id));
            if (["lyrics", "description"].includes(source.section)) link.hash = source.section;
            let label = source.label || source.id;
            const scores = songScores.get(source.id);
            if (scores) {
                for (const [key, name] of [["lyrics", "가사 점수"], ["description", "설명 점수"]]) {
                    if (Number.isFinite(scores[key])) label += ` · ${name} ${scores[key].toFixed(3)}`;
                }
                songScores.delete(source.id);
            }
            appendText(item, "small", " " + label, "source-id");
            if (source.post_id) {
                const post = appendText(item, "a", source.comment_id ? "근거 댓글" : "근거 게시글");
                post.href = "/posts/" + encodeURIComponent(source.post_id);
                if (source.comment_id) post.hash = "comment-" + source.comment_id;
                else if (source.section === "lyrics") post.hash = "lyrics";
            }
            list.append(item);
        }
        references.append(list);
        data.sources.forEach((source, i) => {
            if (source.drum_pattern) list.children[i].append(drumPattern(source.drum_pattern));
            if (source.vocal_pattern?.notes?.length && source.vocal_pattern.duration > 0) {
                list.children[i].append(vocalPattern(source.vocal_pattern));
            }
            if (source.bars?.length) list.children[i].append(noteDetails(source.bars));
        });
        connectSongVideos(data.sources, references);
    }
    if (remainingSongs.length) {
        appendText(references, "h3", exactSearch ? "다른 일치 곡" : "나머지 검색 순위");
        const list = document.createElement(exactSearch ? "ul" : "ol");
        if (!exactSearch) list.start = 2;
        list.className = "song-rankings";
        for (const song of remainingSongs) {
            const item = document.createElement("li");
            const link = appendText(item, "a", [song.title, song.artist].filter(Boolean).join(" · "));
            link.href = output.dataset.detailUrl.replace("SOURCE_ID", encodeURIComponent(song.id));
            if (song.shared_chords) appendText(item, "small", " · 연속 " + song.shared_chords + "코드", "source-id");
            list.append(item);
        }
        references.append(list);
    }
    return references;
}

function renderToolDetails(container, data) {
    if (data.answer_origin === "evidence") {
        const revised = data.steps?.some(step => step.revision);
        appendText(container, "p", revised ? "답변을 검증하지 못해 검색에서 확인한 자료를 표시했어요." : "검색한 자료를 그대로 인용했어요.", "ai-meta");
    }
    if (data.used_tools?.length || data.steps?.length) {
        const details = document.createElement("details");
        details.className = "tool-details";
        const summary = data.used_tools?.length
            ? "사용한 도구 " + data.used_tools.length + "개"
            : "도구 호출 기록 · " + data.steps.length + "회 시도";
        appendText(details, "summary", summary);
        if (data.steps?.length) {
            const log = document.createElement("ol");
            for (const step of data.steps) {
                const item = document.createElement("li");
                appendText(item, "code", step.tool);
                const reason = step.error?.message || (step.insufficient ? "근거 부족" : step.cited ? "답변에 인용" : "조회");
                appendText(item, "span", [reason, ...(step.sources || [])].join(" · "));
                log.append(item);
            }
            details.append(log);
        } else {
            for (const tool of data.used_tools) appendText(details, "code", tool);
        }
        container.append(details);
    }
    if (data.mode === "local") {
        appendText(container, "p", "로컬 검색·규칙 기반 결과", "ai-meta");
    } else if (data.mode === "raon") {
        appendText(container, "p", "Raon", "ai-meta");
    }
}

async function runAi(url, payload, button, draftForm = null) {
    if (output.getAttribute("aria-busy") === "true") return;
    output.hidden = false;
    output.setAttribute("aria-busy", "true");
    output.textContent = output.dataset.sourceHeading ? "곡 자료를 확인하고 있어요." : "게시판 자료를 확인하고 있어요.";
    if (songQuestion) {
        rememberQuestion(payload.question);
        askForm.setAttribute("aria-busy", "true");
        for (const example of document.querySelectorAll("[data-example]")) example.disabled = true;
        if (output.getBoundingClientRect().bottom > window.innerHeight) {
            output.scrollIntoView({block: "center", behavior: "smooth"});
        }
    }
    button.disabled = true;
    try {
        const response = await fetch(url, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "AI 요청을 처리하지 못했어요.");
        showResult(data, draftForm);
    } catch (error) {
        resultHeader("요청 오류");
        appendText(output, "p", error.message || "AI 요청을 처리하지 못했어요.", "form-error");
    } finally {
        output.setAttribute("aria-busy", "false");
        askForm?.removeAttribute("aria-busy");
        for (const example of document.querySelectorAll("[data-example]")) example.disabled = false;
        button.disabled = false;
    }
}

const askForm = document.querySelector("[data-ask]");
const songQuestion = document.querySelector("#song-question");
if (songQuestion) {
    if (askForm.dataset.subject) songQuestion.maxLength -= askForm.dataset.subject.length + 1;
    songQuestion.addEventListener("input", () => {
        songQuestion.style.height = "auto";
        songQuestion.style.height = songQuestion.scrollHeight + "px";
    });
    songQuestion.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
        event.preventDefault();
        if (!event.repeat) songQuestion.form.requestSubmit();
    });
}

if (askForm && !askForm.hasAttribute("data-chat")) {
    askForm.addEventListener("submit", (event) => {
        event.preventDefault();
        let request = askForm.elements.question.value.trim();
        if (!request) {
            askForm.elements.question.focus();
            return;
        }
        const subject = askForm.dataset.subject;
        if (subject && !request.startsWith(subject)) request = subject + " " + request;
        const button = event.submitter || askForm.querySelector("button");
        if (button.value === "agent") {
            runAi(askForm.dataset.agentUrl, {request}, button);
        } else {
            runAi(askForm.dataset.ragUrl, {question: request}, button);
        }
    });
}

const summaryButton = document.querySelector("[data-summarize]");
if (summaryButton) {
    summaryButton.addEventListener("click", () => {
        runAi(summaryButton.dataset.agentUrl, {
            request: "이 게시글을 요약하고 댓글 흐름을 정리해 줘.",
            post_id: summaryButton.dataset.postId,
        }, summaryButton);
    });
}

const draftButton = document.querySelector("[data-draft-check]");
if (draftButton) {
    draftButton.addEventListener("click", () => {
        const draftForm = draftButton.form;
        const bodyInput = draftForm.elements.body;
        if (!bodyInput.value.trim()) {
            bodyInput.focus();
            output.hidden = false;
            output.textContent = "AI로 점검할 본문을 입력해 주세요.";
            return;
        }
        runAi(draftButton.dataset.agentUrl, {
            request: "새 글을 올리기 전에 중복 가능성과 제목, 태그를 점검해 줘.",
            draft: {title: draftForm.elements.title.value, body: bodyInput.value},
        }, draftButton, draftForm);
    });
}
