// A pair belongs to one retrieval result. Never infer its direction from citation order.
function comparisonTimes(source, clip, performance) {
    if (!clip || !(clip.end > clip.start)) return [];
    const bars = (performance?.bars || []).filter(([start, end]) => end > clip.start && start < clip.end);
    const times = [clip.start];
    if (source.chords) {
        for (const [, label, fraction] of source.chords.slice(1)) {
            const bar = bars.find(b => b[2] === label);
            if (!bar) return [];
            const at = bar[0] + (bar[1] - bar[0]) * fraction;
            if (at <= times.at(-1) || at >= clip.end) return [];
            times.push(at);
        }
    } else {
        for (const [start] of bars) if (start > clip.start) times.push(start);
    }
    return [...times, clip.end];
}

function comparisonPhase(times, time) {
    if (times.length < 2 || time < times[0] || time >= times.at(-1)) return null;
    const index = times.findIndex(t => t > time) - 1;
    return index + (time - times[index]) / (times[index + 1] - times[index]);
}

// The two recordings share musical positions, never elapsed seconds.
// A short retrieved motif is one phrase. For longer matches favour a rest
// or the return of the opening chord close to a four-unit boundary.
function comparisonPhrases(slots, kind) {
    if (!slots.every(s => s?.clip && s.clip.end > s.clip.start)) return [];
    const whole = slots.map(s => [s.clip.start, s.clip.end]);
    if (kind === "vocal_difficulty") {
        for (const [i, s] of slots.entries()) {
            if (["lyric", "slur"].includes(s.clip.playback_kind)) whole[i][0] = s.clip.playback_start;
        }
        return [whole];
    }
    const size = slots[0].times.length - 1;
    if (size <= 4 || slots[1].times.length !== size + 1) return [whole];
    if (kind === "chords" && slots.every(s => new Set(s.source.chords.map(c => c[1])).size <= 4)) return [whole];
    function strength(slot, at) {
        const t = slot.times[at];
        const chord = slot.source.chords;
        if (chord) return Number(chord[at][0] === chord[0][0]);
        // Prefer a barline where the player has released the previous note.
        let release = -Infinity;
        for (const [start, end] of slot.events || []) {
            if (start >= t) break;
            release = Math.max(release, end);
        }
        return Number(Number.isFinite(release) && t - release >= (t - slot.times[at-1]) / 4);
    }
    const phrases = [];
    let first = 0;
    while (first < size) {
        let last = size;
        if (size - first > 4) {
            const middle = first + Math.min(4, Math.ceil((size - first) / 2));
            let best = -Infinity;
            for (let at = Math.max(first + 2, middle - 1); at <= Math.min(size - 2, middle + 1); at++) {
                const score = strength(slots[0], at) + strength(slots[1], at) - Math.abs(at - middle);
                if (score > best || (score === best && at === middle)) { best = score; last = at; }
            }
        }
        phrases.push(slots.map(s => [s.times[first], s.times[last]]));
        first = last;
    }
    return phrases;
}

function renderComparison(content, data) {
    const {kind, pairs} = data.comparison;
    const view = appendText(content, "section", "", "comparison");
    view.setAttribute("aria-label", "두 곡의 구간 비교");
    const toolbar = appendText(view, "div", "", "compare-controls");
    const action = (label, fn) => {
        const button = appendText(toolbar, "button", label);
        button.type = "button";
        button.onclick = fn;
        button.disabled = true;
        return button;
    };
    const a = action("A만 듣기", () => solo(0));
    const both = action("악구 번갈아 듣기", () => sequence ? stop() : start(0, true));
    const b = action("B만 듣기", () => solo(1));
    const message = appendText(view, "div", "", "compare-notice");
    message.setAttribute("role", "status");
    const grid = appendText(view, "div", "", "compare-grid");
    const cards = ["A", "B"].map(letter => {
        const card = appendText(grid, "section", "", "compare-side");
        card.setAttribute("aria-label", letter === "A" ? "A 기준곡" : "B 비교곡");
        return card;
    });
    const slots = [null, null];
    let active = null, sequence = false, waitingForPair = false;
    let phrases = [], phrase = 0, firstSide = 0;
    const removed = new MutationObserver(() => {
        if (view.isConnected) return;
        removed.disconnect();
        slots.forEach(slot => slot?.request.abort());
    });
    removed.observe(output, {childList: true, subtree: true});

    function controls() {
        const [left, right] = slots;
        a.disabled = !left?.player || !left.clip;
        b.disabled = !right?.player || !right.clip;
        both.disabled = !sequence && (a.disabled || b.disabled || !phrases.length);
        const progress = phrases.length > 1 ? " · " + (phrase + 1) + "/" + phrases.length : "";
        both.textContent = sequence ? "비교 중지" + progress : "악구 번갈아 듣기";
        both.setAttribute("aria-pressed", String(sequence));
        [a, b].forEach((button, i) => {
            const playing = active === i;
            button.setAttribute("aria-pressed", String(playing && !sequence));
            button.textContent = (i ? "B" : "A") + (playing && !sequence ? " 멈춤" : "만 듣기");
            cards[i].classList.toggle("playing", playing);
        });
    }
    function select(i) {
        view.currentCard = cards[i];
        view.currentPair = slots.map(s => s.source);
        output.dispatchEvent(new CustomEvent("songselected", {detail: slots[i].source}));
    }
    function stop() {
        active = null;
        sequence = waitingForPair = false;
        for (const slot of slots) {
            if (!slot) continue;
            slot.seeking = false;
            slot.player?.pauseVideo();
        }
        controls();
    }
    function focus(i) {
        active = i;
        slots[1-i]?.player?.pauseVideo();
        select(i);
        controls();
    }
    function solo(i) {
        if (active === i && !sequence) return stop();
        start(i, false);
    }
    function advance(i) {
        if (i !== firstSide) phrase = (phrase + 1) % phrases.length;
        start(1-i, true, true);
    }
    function start(i, chain, continuing = false) {
        const slot = slots[i];
        if (!slot?.player || !slot.clip) return stop();
        if (!continuing) {
            firstSide = i;
            phrase = 0;
        }
        message.textContent = "";
        waitingForPair = false;
        sequence = chain;
        focus(i);
        slot.seeking = performance.now() + 2000;
        slot.playFrom = chain ? phrases[phrase][i][0] : slot.clip.start;
        slot.player.seekTo(slot.playFrom, true);
        slot.player.playVideo();
        if (cards[1].offsetTop !== cards[0].offsetTop) {
            const scroller = view.closest(".music-info");
            if (scroller) scroller.scrollTop += cards[i].getBoundingClientRect().top - toolbar.getBoundingClientRect().bottom;
            else cards[i].scrollIntoView({block: "nearest"});
        }
    }
    function highlight(slot, index) {
        if (!slot?.chips || slot.index === index) return;
        slot.chips[slot.index]?.classList.remove("current");
        slot.chips[index]?.classList.add("current");
        slot.index = index;
    }
    function tick(i, time, state) {
        const slot = slots[i], other = slots[1-i];
        if (active !== i) return active !== null;
        if (slot.seeking && performance.now() < slot.seeking &&
            (state !== 1 || Math.abs(time - slot.playFrom) > 1)) return true;
        slot.seeking = false;
        if (sequence && state === 1 && time >= phrases[phrase][i][1]) {
            advance(i);
            return true;
        }
        const phase = comparisonPhase(slot.times, time);
        const index = phase == null ? -1 : Math.floor(phase);
        highlight(slot, index);
        if (other?.draw && slot.times.length === other.times.length) {
            highlight(other, index);
            if (index >= 0) {
                const first = other.times[index], next = other.times[index + 1];
                other.draw(first + (next - first) * (phase - index));
            }
        }
        return false;
    }
    function observe(i, slot) {
        const error = text => {
            if (active === i || sequence) stop();
            waitingForPair = false;
            message.textContent = (i ? "B" : "A") + " · " + text;
        };
        return {
            attach(draw) { slot.draw = draw; },
            ready(player) {
                slot.player = player;
                controls();
                if (waitingForPair && active !== null && !both.disabled) start(active, true);
            },
            state(state) {
                if (state === 1 && active !== i) {
                    // A click on either embedded video also starts comparison.
                    // The explicit solo buttons set active before playVideo().
                    if (!both.disabled) start(i, true);
                    else {
                        waitingForPair = true;
                        sequence = false;
                        focus(i);
                    }
                } else if (state === 0 && active === i && sequence && !slot.seeking) {
                    advance(i);
                } else if ((state === 2 || state === 0) && active === i && !slot.seeking) {
                    active = null;
                    sequence = waitingForPair = false;
                    controls();
                }
            },
            tick: (time, state) => tick(i, time, state),
            blocked() { slot.seeking = false; error("영상에서 재생 버튼을 눌러 주세요."); },
            fail() {
                error("플레이어에 연결하지 못했어요. 아래 YouTube 링크에서 들을 수 있어요.");
                slot.player = null;
                const retry = appendText(cards[i].querySelector("figcaption"), "button", "다시 시도", "clip-link");
                retry.type = "button";
                retry.onclick = () => load(i, slot.source, true);
                controls();
            },
        };
    }
    function markDifferences(slot) {
        if (!slot.drums) return;
        const byBar = new Map();
        for (const [at, , , label] of slot.drums.events) {
            if (!byBar.has(label)) byBar.set(label, []);
            byBar.get(label).push(at);
        }
        slot.drums.differences = new Set();
        for (const [label, n, name] of slot.source.extra_hits) {
            const at = byBar.get(label)?.[n];
            if (at != null) slot.drums.differences.add(at + "|" + name);
        }
    }
    function cite(link, source) {
        link.querySelector(".source-id")?.remove();
        const ref = data.sources.find(s => s.id === source.id && s.clip?.score_id === source.clip.score_id &&
            s.clip.spans[0].start.bar === source.clip.spans[0].start.bar);
        const citation = ref?.label?.match(/^\[\d+\]/)?.[0];
        if (citation) appendText(link, "span", " " + citation, "source-id");
    }
    function showMotif(card, source) {
        const motif = source.motif;
        if (!motif) return;
        const line = card.querySelector(".compare-motif") || appendText(card, "div", "", "compare-motif");
        line.replaceChildren();
        appendText(line, "small", motif.at + "부터");
        const notes = appendText(line, "strong", "");
        for (const [i, pitch] of motif.notes.entries()) {
            const item = appendText(notes, "span", "");
            if (i) appendText(item, "b", motif.intervals[i-1] > 0 ? "↗" : "↘");
            item.append(pitch);
        }
    }
    async function load(i, source, retry = false) {
        const old = slots[i];
        const key = JSON.stringify([source.id, source.clip]);
        if (!retry && old?.key === key && old.player) {
            old.source = source;
            cite(cards[i].querySelector(".compare-heading a"), source);
            showMotif(cards[i], source);
            markDifferences(old);
            if (old.clip) old.draw(old.clip.start, true);
            highlight(old, 0);
            return;
        }
        old?.request.abort();
        const slot = slots[i] = {key, source, request: new AbortController(), times: []};
        const {signal} = slot.request;
        const card = cards[i];
        card.replaceChildren();
        const heading = appendText(card, "header", "", "compare-heading");
        appendText(heading, "span", i ? "B" : "A", "side-letter");
        const details = appendText(heading, "div", "");
        const link = appendText(details, "a", source.title);
        cite(link, source);
        link.href = output.dataset.detailUrl.replace("SOURCE_ID", encodeURIComponent(source.id));
        link.target = "_blank";
        link.rel = "noopener";
        appendText(details, "small", [source.artist, source.range, source.bpm && source.bpm + " BPM"].filter(Boolean).join(" · "));
        const figure = videoPlaceholder();
        preparePitchPanel(figure);
        card.append(figure);
        showMotif(card, source);
        if (source.chords) {
            const row = appendText(card, "div", "", "compare-chords");
            slot.chips = source.chords.map(([symbol, label]) => {
                const chip = appendText(row, "span", symbol);
                chip.title = label + "마디";
                return chip;
            });
        }
        controls();
        try {
            const {id, clip, performance} = await fetchSongVideo(source, signal);
            if (signal.aborted) return;
            slot.clip = clip;
            slot.times = comparisonTimes(source, clip, performance);
            slot.events = performance?.parts?.find(p => p.id === performance.selected)?.events;
            phrases = comparisonPhrases(slots, kind);
            if (!clip) appendText(card, "small", "시간 정보가 없어 영상 처음부터 재생해요.", "compare-notice");
            if (source.extra_hits && performance) {
                slot.drums = performance.parts.find(p => p.id === performance.selected && p.instrument === "drums");
                markDifferences(slot);
            }
            mountSongVideo(figure, id, source.title, clip && {...clip, playback_start: clip.start},
                false, performance, signal, observe(i, slot));
            const external = figure.querySelector("figcaption a");
            external.textContent = "YouTube에서 보기 ↗";
            if (performance && slot.chips) highlight(slot, 0);
        } catch {
            if (!signal.aborted) showVideoFailure(figure, "영상을 불러오지 못했어요.", () => load(i, source, true));
        }
    }
    const options = [];
    const note = appendText(view, "p", "", "comparison-note");
    function choose(index) {
        stop();
        phrases = [];
        message.textContent = "";
        const [left, right] = pairs[index];
        load(0, left);
        load(1, right);
        phrases = comparisonPhrases(slots, kind);
        controls();
        for (const [j, option] of options.entries()) option.setAttribute("aria-pressed", String(index === j));
        note.textContent = "";
        if (kind === "vocal_difficulty") note.textContent = "각 곡에서 높은 음역이 가장 오래 이어지는 구간을 비교해요. 초는 구간 길이, 반음은 곡 전체의 음역 폭이에요.";
        if (kind === "melody") note.textContent = "화살표는 두 곡에서 닮은 보컬 선율을 보여줘요. 같은 높이가 이어지면 한 음으로 표시해요.";
        if (kind === "pattern" && data.mode === "similar_rhythms") {
            note.textContent = "두 구간에서 음이 시작되는 박을 비교해 보세요. 동시에 울리는 화음은 한 번으로 세었어요.";
        }
        if (kind === "pattern" && left.extra_hits && right.extra_hits) {
            note.textContent = (left.extra_hits.length || right.extra_hits.length)
                ? "두 구간에서 악기나 박자가 다른 타격은 주황색으로 표시해요."
                : "두 구간의 타격 위치와 악기 구성이 같아요.";
        }
        select(0);
        view.closest(".music-info")?.scrollTo({top: 0});
    }
    if (pairs.length > 1) {
        const list = appendText(view, "details", "", "compare-list");
        appendText(list, "summary", "다른 곡과 비교하기 · " + pairs.length + "곡");
        for (const [i, [, song]] of pairs.entries()) {
            const row = appendText(list, "button", "");
            row.type = "button";
            appendText(row, "small", String(i+1));
            appendText(row, "span", song.title);
            appendText(row, "small", song.artist);
            row.addEventListener("click", () => { choose(i); list.open = false; });
            options.push(row);
        }
    }
    choose(0);
    return view;
}
