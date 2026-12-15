// The score clock is mapped to the linked recording on the server. The only
// playback clock here is the embedded player (including seeks and rate changes).
function pitchName(midi) {
    const names = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
    const note = Math.round(midi);
    return names[note % 12] + (Math.floor(note / 12) - 1);
}

let playerApi;
function loadPlayerApi() {
    if (window.YT?.Player) return Promise.resolve(window.YT);
    if (!playerApi) {
        playerApi = new Promise((resolve, reject) => {
            window.onYouTubeIframeAPIReady = () => resolve(window.YT);
            const script = document.createElement("script");
            script.src = "https://www.youtube.com/iframe_api";
            script.onerror = () => {
                playerApi = null;
                script.remove();
                reject(new Error("YouTube 재생 시간 연결 실패"));
            };
            document.head.append(script);
        });
    }
    return playerApi;
}

function preparePitchPanel(figure) {
    const existing = figure.querySelector(".pitch-panel");
    if (existing) return existing;
    const panel = document.createElement("div");
    panel.className = "pitch-panel";
    panel.setAttribute("aria-label", "재생 위치에 맞춘 악보");
    figure.querySelector(".video-frame").after(panel);
    return panel;
}

function drumLane(voice) {
    if (voice.includes("하이햇")) return "하이햇";
    if (voice.includes("탐")) return "탐";
    if (voice.includes("킥")) return "킥";
    if (voice.includes("스네어")) return "스네어";
    if (/라이드|크래시|차이나|스플래시/.test(voice)) return "심벌";
    return "기타";
}

// First event strictly after time. Rebuild only a few seconds of the roll on
// a seek, even for dense piano and drum parts with thousands of attacks.
function afterTime(events, time) {
    let a = 0, b = events.length;
    while (a < b) {
        const mid = (a + b) >> 1;
        if (events[mid][0] <= time) a = mid + 1;
        else b = mid;
    }
    return a;
}

function drawPart(grid, track, bars, clip) {
    const {events, instrument} = track;
    const drums = instrument === "drums";
    grid.classList.toggle("has-measures", !!bars.length);
    if (!events.length) {
        appendText(grid, "small", "영상과 연결된 타격이 없어요. 전체 악보에서 마디를 확인하세요.");
        return () => ({playing: []});
    }
    const scale = appendText(grid, "div", "", "vocal-scale");
    const roll = appendText(grid, "div", "", "vocal-roll");
    const strip = appendText(roll, "div", "", "pitch-strip");
    const spacing = drums ? .009 : syllableSpacing(events);
    roll.classList.toggle("with-lyrics", !drums && !!spacing);
    let span = drums ? 5 : 8;
    const percent = seconds => seconds / span * 100 + "%";
    const sustain = drums ? .1 : Math.max(...events.map(e => e[1] - e[0]));
    let position;
    if (drums) {
        const used = new Set(events.flatMap(e => e[2].map(drumLane)));
        const lanes = ["심벌", "하이햇", "탐", "스네어", "킥", "기타"].filter(k => used.has(k));
        for (const lane of lanes) appendText(scale, "span", lane);
        position = (voice, layer, layers) =>
            (lanes.indexOf(drumLane(voice)) + (layer + .5) / layers) / lanes.length * 100;
        roll.style.setProperty("--rows", lanes.length);
    } else {
        const pitches = events.map(e => e[2]);
        const high = Math.max(...pitches), low = Math.min(...pitches);
        appendText(scale, "span", pitchName(high));
        if (low !== high) appendText(scale, "span", pitchName(low));
        position = value => high === low ? 50 : 7 + 86 * (high - value) / (high - low);
        roll.style.setProperty("--note-height", Math.min(9, Math.max(4, 165 / (high - low + 1))) + "px");
    }
    grid.classList.toggle("drum-roll", drums);
    let origin, visible, width, differences;
    return time => {
        if (origin !== Math.floor(time) || width !== roll.clientWidth || differences !== track.differences) {
            differences = track.differences;
            width = roll.clientWidth;
            if (spacing) span = Math.min(drums ? 5 : 8, Math.max(1.5, width * spacing));
            origin = Math.floor(time);
            strip.replaceChildren();
            visible = [];
            const from = origin - span * .32, to = origin + span * .68 + 1;
            // Share the note strip's transform so tempo changes, rests and seeks
            // move the barlines by exactly the same amount as the notes.
            const firstBar = Math.max(0, afterTime(bars, from) - 1);
            for (let i = firstBar; i < bars.length && bars[i][0] <= to; i++) {
                const [start, end] = bars[i];
                const line = appendText(strip, "span", "", "measure-line");
                line.style.left = percent(start - origin);
                line.setAttribute("aria-hidden", "true");
                if (end <= to && (!bars[i + 1] || end + .001 < bars[i + 1][0])) {
                    const edge = appendText(strip, "span", "", "measure-line");
                    edge.style.left = percent(end - origin);
                }
            }
            const left = afterTime(events, from - sustain);
            const right = afterTime(events, to);
            let lastWord;
            for (let i = left; i < right; i++) {
                const [start, end, value, bar, word] = events[i];
                const until = drums ? Math.min(start + .1, events[i+1]?.[0] ?? Infinity) : end;
                const voices = drums ? value : [value];
                const rows = drums ? voices.map(drumLane) : [];
                for (const [index, v] of voices.entries()) {
                    const name = drums ? v : pitchName(v);
                    const mark = appendText(strip, "i", "");
                    mark.style.left = percent(start - origin);
                    if (drums) {
                        const same = row => row === rows[index];
                        const layers = rows.filter(same).length;
                        mark.style.top = position(v, rows.slice(0, index).filter(same).length, layers) + "%";
                        mark.style.setProperty("--layers", layers);
                    } else {
                        mark.style.top = position(v) + "%";
                        mark.style.width = percent(end - start);
                    }
                    mark.title = bar + "마디 · " + name;
                    if (track.differences?.has(start + "|" + name)) mark.classList.add("different-hit");
                    if (word && lastWord !== start) {
                        attachSyllable(mark, word);
                        lastWord = start;
                    }
                    if (clip && start >= clip.start && start < clip.end) mark.classList.add("focus-note");
                    visible.push({mark, start, until, name, bar});
                }
            }
        }
        strip.style.transform = "translateX(" + percent(origin - time) + ")";
        const playing = [];
        for (const item of visible) {
            const active = time >= item.start && time < item.until;
            if (item.active !== active) {
                item.mark.classList.toggle("sounding", active);
                item.active = active;
            }
            if (active) playing.push(item);
        }
        const next = events[afterTime(events, time)];
        const pendingBar = !playing.length && next && next[0] - time > span * .68 ? next[3] : null;
        return {playing, pendingBar};
    };
}

function drawPerformance(panel, performance, clip) {
    const {parts, bars, selected} = performance;
    const header = appendText(panel, "div", "", "pitch-header");
    const picker = appendText(header, "select", "", "part-picker");
    picker.setAttribute("aria-label", "악보 파트 선택");
    for (const part of parts) {
        const option = appendText(picker, "option", part.label);
        option.title = part.name;
        option.value = part.id;
    }
    picker.value = selected;
    const kind = appendText(header, "strong", "");
    const status = appendText(header, "span", "");
    const current = appendText(header, "b", "");
    const grid = appendText(panel, "div", "", "vocal-grid");
    let roll, time = clip?.start ?? 0, preview = true;
    function draw(at, beforePlay) {
        time = at;
        preview = beforePlay;
        const {playing, pendingBar} = roll(at);
        const bar = bars[afterTime(bars, at) - 1];
        const where = bar && at < bar[1] ? bar[2] : playing[0]?.bar;
        const label = preview ? "악보 미리보기" : where != null ? where + "마디" : "";
        const notes = [...new Set(playing.map(note => note.name))].join(" · ") ||
            (pendingBar != null ? "다음 " + pendingBar + "마디" : "–");
        if (status.textContent !== label) status.textContent = label;
        if (current.textContent !== notes) {
            current.textContent = notes;
            current.title = notes;
        }
        panel.classList.toggle("synced", !preview);
    }
    function select() {
        const part = parts[picker.selectedIndex];
        panel.dataset.instrument = part.instrument;
        picker.title = part.name;
        kind.textContent = part.instrument === "drums" ? "타격 흐름" : "음정 흐름";
        grid.replaceChildren();
        roll = drawPart(grid, part, bars, clip);
        draw(time, preview);
    }
    picker.addEventListener("change", select);
    select();
    return draw;
}

async function followPerformance(iframe, panel, performance, clip, signal, observer) {
    const draw = performance?.parts?.length ? drawPerformance(panel, performance, clip) : () => {};
    observer?.attach(draw);
    let player, frame, timer;
    function stop() {
        cancelAnimationFrame(frame);
        clearTimeout(timer);
    }
    function update({target}) {
        stop();
        if (signal.aborted || !iframe.isConnected) return;
        const state = target.getPlayerState();
        const time = target.getCurrentTime();
        if (state === -1 || state === 5 || !Number.isFinite(time)) {
            draw(clip?.start ?? 0, true);
            return;
        }
        if (!observer?.tick(time, state)) draw(time);
        if (state === 1) frame = requestAnimationFrame(() => update({target}));
        else if ((!observer && state === 2) || state === 3) timer = setTimeout(() => update({target}), 250);
    }
    signal.addEventListener("abort", () => {
        stop();
        player?.destroy();
    }, {once: true});
    try {
        const api = await loadPlayerApi();
        if (signal.aborted || !iframe.isConnected) return;
        player = new api.Player(iframe, {events: {
            onReady(event) {
                if (signal.aborted) return;
                observer?.ready(event.target);
                update(event);
            },
            onStateChange(event) {
                if (signal.aborted) return;
                observer?.state(event.data);
                update(event);
            },
            onAutoplayBlocked() { if (!signal.aborted) observer?.blocked(); },
            onError() {
                stop();
                if (!signal.aborted) {
                    draw(clip?.start ?? 0, true);
                    observer?.fail();
                }
            },
        }});
    } catch {
        if (!signal.aborted) observer?.fail();
        // A blocked player API must leave the ordinary embed and static score usable.
        stop();
    }
}
