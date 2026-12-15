// Run with node --test test_compare.js. No video network or browser required.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const script = require("node:fs").readFileSync(__dirname + "/static/compare.js", "utf8");

function sample(start, period, count) {
    const times = Array.from({length: count + 1}, (_, i) => start + period * i);
    return {clip: {start, end: times.at(-1)}, source: {}, times};
}

test("match bar boundaries independently of tempo and prefer a shared rest", () => {
    const scope = {};
    vm.runInNewContext(script, scope);
    const left = sample(10, 2, 7), right = sample(50, 3, 7);
    for (const track of [left, right]) {
        track.events = track.times.slice(1).map((end, i) => [track.times[i], i === 2 ? end - 1 : end]);
    }
    assert.equal(JSON.stringify(scope.comparisonPhrases([left, right], "pattern")),
        JSON.stringify([[[10, 16], [50, 59]], [[16, 24], [59, 71]]]));
    right.times = [];
    assert.equal(scope.comparisonPhrases([left, right], "pattern").length, 1);
    right.clip.end = null;
    assert.equal(scope.comparisonPhrases([left, right], "pattern").length, 0);
});

test("A1 B1 A2 B2 loop, stop, solo and starting from the second player", async () => {
    const buttons = [], controls = [], plays = [];
    const tracks = [sample(10, 2, 8), sample(50, 3, 8)];
    const element = () => ({
        setAttribute() {}, append() {}, replaceChildren() {}, closest() {}, querySelector() {return null;},
        classList: {toggle() {}},
    });
    const scope = {
        performance, AbortController, CustomEvent, MutationObserver: class { observe() {} },
        output: {dataset: {detailUrl: "/songs/SOURCE_ID"}, dispatchEvent() {}},
        appendText(parent, tag) {
            const item = element();
            if (tag === "button") buttons.push(item);
            return item;
        },
        videoPlaceholder: () => ({querySelector: () => element()}),
        preparePitchPanel() {},
        async fetchSongVideo({id}) {
            const {times, clip} = tracks[id];
            const bars = times.slice(1).map((end, i) => [times[i], end, String(i+1)]);
            return {id, clip, performance: {bars}};
        },
        mountSongVideo(figure, id, title, clip, autoplay, score, signal, obs) {
            controls[id] = obs;
            obs.ready({seekTo(at) {plays.push([id, at]);}, playVideo() {}, pauseVideo() {}});
        },
        showVideoFailure() {assert.fail("mock player failed");}
    };
    vm.runInNewContext(script, scope);
    const pair = tracks.map((_, id) => ({id, clip: {}}));
    scope.renderComparison(element(), {sources: [], comparison: {kind: "pattern", pairs: [pair]}});
    await new Promise(resolve => setImmediate(resolve));
    const [a, both] = buttons;
    assert.equal(both.disabled, false);
    assert.deepEqual(plays, []);
    both.onclick();
    for (const [side, start, end] of [[0,10,18],[1,50,62],[0,18,26],[1,62,74]]) {
        controls[side].tick(start, 1);
        controls[side].tick(end, 1);
    }
    assert.deepEqual(plays, [[0,10],[1,50],[0,18],[1,62],[0,10]]);
    both.onclick();
    controls[0].tick(26, 1);
    assert.equal(plays.length, 5);
    a.onclick();
    controls[0].tick(10, 1);
    controls[0].tick(26, 1);
    assert.equal(plays.length, 6);
    a.onclick();
    controls[1].state(1);
    controls[1].tick(50, 1);
    controls[1].tick(62, 1);
    assert.deepEqual(plays.slice(-2), [[1,50],[0,10]]);
});
