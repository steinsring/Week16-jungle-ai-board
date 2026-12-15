// Node's event loop drives the real submit, stop and retry handlers.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const {setImmediate: flush} = require("node:timers/promises");
const script = require("node:fs").readFileSync(__dirname + "/static/chat.js", "utf8");

test("stop and retry preserve the next draft and original song selection", async () => {
    const nodes = new Map();
    function node(key) {
        if (!nodes.has(key)) nodes.set(key, Object.assign(new EventTarget(), {
            querySelector: node, textContent: "", selectedOptions: [], setAttribute() {}, remove() {}, append() {},
            dataset: {detailUrl: "/songs/SOURCE_ID"}, content: {children: [{cloneNode() {}}]},
        }));
        return nodes.get(key);
    }
    const calls = [];
    const output = node("output"), askForm = node("form"), songQuestion = node("input");
    vm.runInNewContext(script, {
        document: {querySelector: node, querySelectorAll: () => []},
        ResizeObserver: class { observe() {} }, AbortController, Event,
        output, askForm, songQuestion, rememberQuestion() {},
        appendText: (parent, tag, text) => node(text),
        fetch: (url, {body, signal}) => new Promise((resolve, reject) => {
            calls.push(JSON.parse(body));
            signal.addEventListener("abort", () => reject(signal.reason));
        }),
    });
    const select = id => output.dispatchEvent(new CustomEvent("songselected", {detail: {id}}));
    select("A");
    songQuestion.value = "이 곡 댓글은?";
    askForm.dispatchEvent(new Event("submit"));
    assert.equal(songQuestion.value, "");
    songQuestion.value = "다음 질문";
    askForm.dispatchEvent(new Event("submit"));
    assert.equal(calls.length, 1);
    node(".stop").dispatchEvent(new Event("click"));
    await flush();
    select("B");
    node("다시 질문하기").dispatchEvent(new Event("click"));
    assert.equal(songQuestion.value, "다음 질문");
    assert.equal(calls[0].listening.song, "A");
    assert.deepEqual(calls[1], calls[0]);
});

test("empty board replies keep the selected music turn through repeated questions", () => {
    const node = Object.assign(new EventTarget(), {
        querySelector() { return this; }, content: {children: []},
    });
    const env = {
        document: {querySelector: () => node},
        output: node, askForm: node, ResizeObserver: class { observe() {} },
        renderAnswer() {}, renderToolDetails() {},
    };
    vm.runInNewContext(script.replace(/\}\)\(\);\s*$/, `
        context = [{question: "드라우닝", songs: ["Drowning"]}];
        for (const intent of ["board_qa", "summary", "summary"]) {
            renderReply({}, "이거 댓글엔 무슨 내용이 있음?",
                {kind: "board", intent, answer: "확인 불가", sources: []}, context);
        }
        globalThis.last = context.at(-1);
    })();`), env);
    assert.equal(env.last.songs[0], "Drowning");
});
