"""Retrieve contrasting practice passages from one edition of a drum part."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
from math import ceil
from statistics import median

from score_analysis import note_position, time_at, unpack
from score_retrieval import cosine, load_part, note_onsets, vector
from song_score_search import score_location

FOCUSES = {
    "difficulty": "종합 연주 부담 (시점 밀도·지속성·조합 전환)",
    "hits": "순간 타수",
    "speed": "순간 연타",
    "variety": "다양한 악기",
    "sustain": "지속 연타",
    "roll": "같은 악기 등간격 연타",
    "change": "직전 마디와 대비",
    "rarity": "곡 안에서 드문 패턴",
}


@dataclass
class Onset:
    seconds: float
    start: dict
    end: dict
    voices: list


def timed_onsets(rows, timeline):
    """Group simultaneous attacks before sliding windows across measure boundaries."""
    events, boundaries = [], [0]
    elapsed = 0
    for i, (row, bar) in enumerate(zip(rows, timeline)):
        groups = defaultdict(list)
        for note, voice in note_onsets(row):
            groups[note.get("offset", 0)].append((note, voice))
        for offset, group in sorted(groups.items()):
            quarter = offset / row["divisions"]
            relative = time_at(bar, quarter)
            if relative is None or quarter >= bar["quarters"]:
                return [], []
            finish = min(bar["quarters"], quarter + max(n["duration"] for n, _ in group) / row["divisions"])
            start = note_position(row["part_id"], i, quarter, group[0][0].get("id"))
            events.append(Onset(elapsed + relative, start, note_position(row["part_id"], i, finish),
                                [voice for _, voice in group]))
        boundaries.append(len(events))
        elapsed += bar["seconds"]
    return events, boundaries


def moving_floor(times, a=0):
    """Minimum distinct onsets in any one second of the next four seconds."""
    # A moving one-second count can decrease only just after an onset leaves
    # the window. Include an onset exactly one second later at that instant.
    stop = bisect_left(times, times[a] + 3 - 1e-8, a)
    return min(bisect_right(times, times[i] + 1 + 1e-8, i) - i - 1 for i in range(a, stop))


def regular_roll(events):
    """A roll shares a drum at every consecutive onset, even when a kick joins.

    Prefer more attacks within a half-open second, then a longer run. Keep the
    complete run across barlines rather than clipping it to the ranking window.
    """
    starts = {}
    best = None
    for i in range(1, len(events)):
        prev, curr = events[i-1], events[i]
        gap = round((curr.seconds - prev.seconds) * 1_000_000)
        common = set(prev.voices).intersection(curr.voices) - {"미확인 타악기"}
        starts = {(v, gap): starts.get((v, gap), i-1) for v in sorted(common) if 0 < gap < 1_000_000}
        for (voice, _), a in starts.items():
            count = i - a + 1
            if count < 3:
                continue
            interval = (curr.seconds - events[a].seconds) / (count - 1)
            rank = min(count, ceil(1 / interval - 1e-8)), count, -gap
            if best is None or rank > best[0]:
                best = rank, a, i + 1, voice
    return best[1:] if best else None


def roll_facts(events, timeline):
    run = regular_roll(events)
    if not run:
        return None
    a, b, voice = run
    first, last = events[a], events[b-1]
    interval = (last.seconds - first.seconds) / (b-a-1)
    companions = Counter(v for e in events[a:b] for v in set(e.voices) if v != voice)
    return {"악기": voice, "첫 타격": score_location(timeline, {"start": first.start}),
            "마지막 타격": score_location(timeline, {"start": last.start}),
            "연속 타수": b-a, "타격 간격(ms)": round(interval * 1000, 1),
            "함께 친 악기별 횟수": dict(sorted(companions.items()))}


def coordination(events):
    """Count changes in the notated kit combination, without assigning hands."""
    groups = [frozenset(event.voices) for event in events]
    changes = sum(a != b for a, b in zip(groups, groups[1:]))
    together = sum(len(group) > 1 for group in groups)
    return changes, together


def practice_load(events, floor):
    """Relative four-second practice priority, not an absolute difficulty grade.

    All four features are rates over the same time scale. The one-second
    minimum measures continuity. Count a chord of any size once in each lane.
    Weights are practice heuristics, not a fitted model of human performance.
    """
    changes, together = coordination(events)
    return (50 * len(events) + 25 * 4 * floor + 20 * changes + 5 * together) / 400


def time_windows(events, duration):
    # Intervals include the first attack but exclude the attack exactly at the right edge.
    times = [e.seconds for e in events]
    totals = [0]
    for event in events:
        totals.append(totals[-1] + len(event.voices))
    best = {}

    def consider(kind, key, a, b, seconds):
        if kind not in best or key > best[kind][0]:
            best[kind] = (key, (a, b, seconds))

    for a, start in enumerate(times):
        b = bisect_left(times, start + 1 - 1e-8, a)
        hits = totals[b] - totals[a]
        consider("hits", hits, a, b, 1)
        consider("speed", b - a, a, b, 1)
        voices = {name for event in events[a:b] for name in event.voices}
        consider("variety", (len(voices), b - a), a, b, 1)
        if start + 4 <= duration + 1e-8:
            stop = bisect_left(times, start + 4 - 1e-8, b)
            floor = moving_floor(times, a)
            if stop - a >= 2:
                consider("difficulty", practice_load(events[a:stop], floor), a, stop, 4)
            if floor:
                consider("sustain", (floor, stop - a), a, stop, 4)
    return {kind: best[kind][1] for kind in FOCUSES if kind in best}


def pattern_windows(rows, timeline, boundaries):
    """Find unusual active bars without treating a rest as the hardest transition."""
    vectors = [vector(row) for row in rows]
    groups = defaultdict(list)
    rates = {}
    for i, row in enumerate(rows):
        # A pickup fills the same 48 slots as an entire bar. Don't compare the two.
        beats = timeline[i]["quarters"] / timeline[i]["beat_quarters"]
        if vectors[i] and boundaries[i+1] > boundaries[i] and abs(beats - row["meter_beats"]) < 1e-7:
            groups[row["meter_beats"], row["meter_beat_type"]].append(i)
            rates[i] = (boundaries[i+1] - boundaries[i]) / timeline[i]["seconds"]
    if not rates:
        return {}, {}
    cutoff = median(rates.values())
    patterns = {}
    for indices in groups.values():
        if len(indices) < 2:
            continue
        for i in indices:
            if rates[i] < cutoff:
                continue
            comparisons = {j: round(cosine(vectors[i], vectors[j]), 6) for j in indices if j != i}
            closest = max(comparisons, key=comparisons.get)
            patterns[i] = (comparisons.get(i-1), comparisons[closest], closest)
    windows = {}
    for key, kind in enumerate(("change", "rarity")):
        candidates = [i for i, p in patterns.items() if p[key] is not None and p[key] < 1]
        if candidates:
            i = min(candidates, key=lambda index: (patterns[index][key], -rates[index], index))
            windows[kind] = boundaries[i], boundaries[i+1], None
    return windows, patterns


def drum_candidates(database, song, score_id, part_id, focus=None):
    """Return evidence per candidate. Citation order is determined by the answering agent."""
    try:
        part = load_part(database, song, "drums", score_id=score_id, part_id=part_id)
    except ValueError:
        return None
    rows, timeline = part.rows, unpack(part.edition["timeline"])
    if len(rows) != len(timeline) or any((bar.get("seconds") or 0) <= 0 for bar in timeline):
        return None
    events, boundaries = timed_onsets(rows, timeline)
    if not events:
        return None
    windows = time_windows(events, sum(bar["seconds"] for bar in timeline))
    roll = regular_roll(events)
    if roll:
        windows["roll"] = (*roll[:2], "roll")
    changes, patterns = pattern_windows(rows, timeline, boundaries)
    selected = defaultdict(list)
    for kind, window in {**windows, **changes}.items():
        selected[window].append(kind)

    sources, evidence, lines, candidates = [], [], [], []
    for (a, b, interval), kinds in selected.items():
        if focus and focus not in kinds:
            continue
        i = len(sources) + 1
        group = events[a:b]
        span = {"start": group[0].start, "end": group[-1].end}
        bar = span["start"]["bar"]
        location = score_location(timeline, span) if interval else part.label(bar)
        name = FOCUSES[focus] if focus else " · ".join(FOCUSES[k] for k in kinds)
        counts = Counter(v for event in group for v in event.voices)
        hits = sum(counts.values())
        if interval == "roll":
            origin = group[0].seconds
            last = group[-1]
            end_bar = timeline[last.start["bar"]]
            release = time_at(end_bar, last.end["q"]) - time_at(end_bar, last.start["q"])
            length = last.seconds - origin + max(.001, release)
            window = f"연타 구간 {length:.2f}초"
        elif interval:
            window = f"{interval}초"
            origin = group[0].seconds
            length = interval
        else:
            window = "한 마디"
            origin = sum(item["seconds"] for item in timeline[:bar])
            length = timeline[bar]["seconds"]
        onsets = [round(e.seconds - origin, 6) for e in group]
        facts = {"후보": name, "시작": location, "측정 범위": window, "동시타 포함 타수": hits,
                 "서로 다른 타격 시점 수": len(group), "악기 종류 수": len(counts), "악기별 타수": counts}
        run = roll_facts(group, timeline)
        if run:
            facts["구간 내 같은 악기 등간격 연타"] = run
        if bar != span["end"]["bar"]:
            facts["마지막 타격 마디"] = part.label(span["end"]["bar"])
        if interval == 4:
            floor = moving_floor([e.seconds for e in group])
            facts["4초 안에서 1초 구간을 옮겨 가며 센 최소 타격 시점 수"] = floor
            if "difficulty" in kinds:
                changes, together = coordination(group)
                facts.update({"초당 평균 타격 시점 수": len(group) / 4,
                              "직전 시점과 악기 조합이 달라진 횟수": changes,
                              "동시타 시점 수": together, "단일 악기 시점 수": len(group) - together,
                              "선정 기준": "곡 안에서 4초간 시점 밀도 50%, 최소 유지 속도 25%, 조합 전환 20%, 동시타 시점 5%로 비교한 추정치"})
                if focus == "difficulty":
                    facts["1초씩 나눈 타격 시점 수"] = [
                        sum(k <= round(t, 8) < k + 1 for t in onsets) for k in range(4)]
                    facts["킥을 포함한 타격 시점 수"] = sum(
                        bool({"킥", "어쿠스틱 킥"}.intersection(e.voices)) for e in group)

        if bar in patterns and interval is None:
            prev, nearest, index = patterns[bar]
            facts["시작 마디의 패턴"] = {"직전 마디 유사도": prev, "가장 닮은 마디": part.label(index),
                                   "가장 닮은 마디와의 유사도": nearest}
            if prev is not None:
                facts["시작 마디의 패턴"]["직전 마디"] = part.label(bar-1)
        candidates.append({"focus": kinds, **facts})
        if len(group) <= 24:
            sequence = []
            for voices, repeats in groupby(group, key=lambda event: sorted(event.voices)):
                count = len(list(repeats))
                action = "·".join(voices) + " 동시타" if len(voices) > 1 else voices[0]
                sequence.append(action + (f" {count}회 연속" if count > 1 else ""))
            facts["연주 순서"] = " → ".join(sequence)
        if focus:
            facts["판본"] = part.edition["edition_title"]
            actions = Counter("·".join(sorted(e.voices)) + (" 동시타" if len(e.voices) > 1 else " 단독")
                              for e in group)
            facts["조합별 타격 시점 수"] = dict(actions)
        label = f"[{i}] 드럼 · {name} · {location}"
        summary = f"**{location}** · {name} · {window} 동안 {hits}타, 타격 시점 {len(group)}개"
        if interval == "roll":
            summary = (f"**{run['첫 타격']}**부터 **{run['마지막 타격']}**까지 "
                       f"**{run['악기']} {run['연속 타수']}연타**가 약 {run['타격 간격(ms)']:g}ms 간격으로 이어져요.")
            for voice, count in run["함께 친 악기별 횟수"].items():
                if count <= 8:
                    positions = "·".join(str(n) for n, e in enumerate(group, 1) if voice in e.voices)
                    summary += f" {voice} 동시타는 연타 중 {positions}번째에 나와요."
                else:
                    summary += f" {voice} 동시타는 총 {count}회예요."
        sources.append({"id": song["id"], "title": song["title"], "label": label,
                        "clip": {"score_id": score_id, "preferred_part": part.edition["part_id"], "spans": [span]},
                        "drum_pattern": {"window": window, "duration": round(length, 6),
                                         "edition": part.edition["edition_title"],
                                         "onsets": list(zip(onsets, [e.voices for e in group]))}})
        item = {"citation": f"[{i}]", "text": summary, "data": facts}
        if focus == "roll":
            # Stickings are not encoded. Preserve the measured instrument
            # sequence and co-hit indices verbatim when the agent cites it.
            item["examples"] = [summary]
        if focus and len(group) > 4:
            # The chart and MCP retain the exact sequence. Give the writer
            # verified counts so it need not recount or reorder a long roll.
            item["agent_facts"] = {k: v for k, v in facts.items() if k != "연주 순서"}
        evidence.append(item)
        lines.append(f"{summary} [{i}]")
    if not sources:
        return None
    return {"answer": "\n\n".join(lines), "mode": "score_section", "insufficient": False, "song_scores": [song],
            "sources": sources, "evidence": evidence,
            **({"candidates": candidates} if not focus else {}),
            "part_scope": {"song": song["id"], "part": "drums", "score_id": score_id, "part_id": part_id,
                           "edition": part.edition["edition_title"]}}
