"""Find vocal practice passages on the score clock, keeping the edition and voice fixed."""
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby

from score_analysis import note_position, time_at, unpack
from score_notation import midi_pitch, number
from score_retrieval import load_part
from song_score_search import pitches, score_location

FOCUSES = {
    "tessitura": "높은 음역이 이어지는 구간",
    "sustain": "길게 유지하는 고음",
    "phrase": "쉼 없이 이어지는 구간",
    "leap": "연속음 사이의 도약",
    "peak": "최고음",
    "low": "최저음",
}
EPSILON = 1e-7


@dataclass
class Note:
    start: dict
    end: dict
    onset: float
    release: float
    pitch: float
    lane: tuple

    @property
    def duration(self):
        return self.release - self.onset


def timed_notes(rows, timeline):
    """Join tied segments only at the same pitch, staff, voice and exact boundary."""
    notes, ties = [], {}
    elapsed = 0
    for i, (row, bar) in enumerate(zip(rows, timeline)):
        events = sorted(unpack(row["event_timing"]), key=lambda e: number(e.get("offset")))
        for event in events:
            if event["type"] != "note" or any(event.get(k) for k in
                    ("isRest", "isCue", "grace", "isGrace", "unpitched")):
                continue
            pitch = midi_pitch(event.get("pitch"))
            offset = number(event.get("offset")) / row["divisions"]
            length = number(event.get("duration")) / row["divisions"]
            if pitch is None or length <= 0 or not 0 <= offset < bar["quarters"]:
                continue
            end = min(offset + length, bar["quarters"])
            start_time, end_time = time_at(bar, offset), time_at(bar, end)
            if start_time is None or end_time is None or end_time <= start_time:
                return []
            lane = event.get("staff", 1), event.get("voice", 1)
            key = lane, pitch
            tie = event.get("tie") or {}
            loc = note_position(row["part_id"], i, offset, event.get("id"))
            stop = note_position(row["part_id"], i, end)
            previous = ties.pop(key, None)
            if tie.get("stop"):
                if not previous or abs(previous.release - (elapsed + start_time)) > EPSILON:
                    continue
                previous.end = stop
                previous.release = elapsed + end_time
                note = previous
            else:
                note = Note(loc, stop, elapsed + start_time, elapsed + end_time, pitch, lane)
                notes.append(note)
            if tie.get("start"):
                ties[key] = note
        elapsed += bar["seconds"]
    return notes


def vocal_lines(notes):
    """A rest, chord or overlap breaks a melodic run. Never jump between singers."""
    voices = defaultdict(list)
    for note in notes:
        voices[note.lane].append(note)
    for voice in voices.values():
        line = []
        sounding_until = -1
        for _, simultaneous in groupby(voice, key=lambda n: n.onset):
            group = list(simultaneous)
            first = group[0]
            isolated = len(group) == 1 and first.onset >= sounding_until - EPSILON
            sounding_until = max(sounding_until, *(n.release for n in group))
            if line and (not isolated or abs(first.onset - line[-1].release) > EPSILON):
                yield line
                line = []
            if isolated:
                line.append(first)
        if line:
            yield line


def upper_threshold(notes):
    """75th percentile weighted by sung note duration, relative to this part only."""
    lengths = Counter()
    for note in notes:
        lengths[note.pitch] += note.duration
    target = sum(lengths.values()) * .75
    for pitch in sorted(lengths):
        target -= lengths[pitch]
        if target <= EPSILON:
            return pitch


def longest(groups):
    return max(groups, key=lambda g: (round(g[-1].release - g[0].onset, 6), len(g), -g[0].onset))


def passages(notes, threshold):
    peak = max(notes, key=lambda n: n.pitch)
    low = min(notes, key=lambda n: n.pitch)
    lines = [line for line in vocal_lines(notes) if len(line) > 1]
    selected = {}
    if threshold > low.pitch:
        runs = [list(group) for line in lines for high, group in groupby(line, key=lambda n: n.pitch >= threshold) if high]
        repeated = [run for run in runs if len(run) > 1]
        if repeated:
            selected["tessitura"] = longest(repeated)
        selected["sustain"] = longest([n] for n in notes if n.pitch >= threshold)
    if lines:
        selected["phrase"] = longest(lines)
        moves = [(a, b) for line in lines for a, b in zip(line, line[1:]) if a.pitch != b.pitch]
        if moves:
            selected["leap"] = max(moves, key=lambda pair: (
                abs(pair[1].pitch - pair[0].pitch), -round(pair[0].duration, 6), -pair[0].onset))
    selected.update(peak=[peak], low=[low])
    return selected


def matched_starts(notes, group):
    """Match exact pitch and millisecond duration sequences on the same voice."""
    def key(note):
        return note.pitch, round(note.duration, 3)

    pattern = [key(n) for n in group]
    starts = []
    for line in vocal_lines(notes):
        if line[0].lane != group[0].lane:
            continue
        sequence = [key(n) for n in line]
        for i in range(len(line) - len(group) + 1):
            if sequence[i:i + len(group)] == pattern:
                starts.append(line[i])
    return starts


def phrase_context(notes, group, location):
    """Measure only bounded gaps on this vocal line, never infer a breath."""
    first, last = group[0], group[-1]
    line = next((run for run in vocal_lines(notes) if first in run), None)
    if not line:
        return {}  # A chord or overlapping part has no unambiguous melody here.
    voice = [note for note in notes if note.lane == first.lane]
    facts = {}

    def before(note, key):
        release = max((n.release for n in voice if n.onset < note.onset - EPSILON), default=None)
        if release is not None and release <= note.onset + EPSILON:
            facts[key] = round(max(0, note.onset - release), 3)

    before(first, "구간 직전 악보상 공백(초)")
    following = next((n for n in voice if n.onset > last.onset + EPSILON), None)
    if following and following.onset >= last.release - EPSILON:
        facts["다음 음까지 악보상 공백(초)"] = round(max(0, following.onset - last.release), 3)
    if len(line) > len(group):
        facts["이 구간을 포함한 연속 구절 시작"] = location(line[0])
        facts["해당 구절 전체의 쉼표 없는 시간(초)"] = round(line[-1].release - line[0].onset, 3)
    if line[0] is not first:
        facts["구간 진입 전 쉼표 없이 이어진 시간(초)"] = round(first.onset - line[0].onset, 3)
        before(line[0], "연속 구절 직전 악보상 공백(초)")
    return facts


def leap_size(delta):
    octaves, remainder = divmod(abs(delta), 12)
    parts = []
    if octaves:
        parts.append(f"{octaves:g}옥타브")
    if remainder:
        parts.append(f"{remainder:g}반음")
    return ("상행 " if delta > 0 else "하행 ") + " + ".join(parts)


def vocal_pattern(group, edition):
    """Keep onset and release on the same microsecond grid for the pitch chart."""
    origin = group[0].onset
    intervals = []
    for n in group:
        start = round(n.onset - origin, 6)
        end = round(n.release - origin, 6)
        intervals.append([start, round(end - start, 6), n.pitch])
    return {"duration": end, "edition": edition, "notes": intervals}


def load_vocal_notes(database, song, score_id, part_id):
    """Use the same edition, ties and transposition for search and playback."""
    try:
        part = load_part(database, song, "vocals", score_id=score_id, part_id=part_id)
    except ValueError:
        return None
    timeline = unpack(part.edition["timeline"])
    if len(timeline) != len(part.rows) or any((bar.get("seconds") or 0) <= 0 for bar in timeline):
        return None
    notes = timed_notes(part.rows, timeline)
    if not notes:
        return None

    # Indexed events retain written pitches. The part summary also incorporates transposition.
    with database.connection() as conn:
        row = conn.execute("SELECT metrics FROM score_analyses WHERE song_id=? AND score_id=?",
                           (song["id"], part.edition["score_id"])).fetchone()
    metric = next((m for m in json.loads(row["metrics"]) if m["part_id"] == part.edition["part_id"]), None)
    if metric:
        shift = metric["highest"] - max(n.pitch for n in notes)
        if abs(metric["lowest"] - min(n.pitch for n in notes) - shift) > EPSILON:
            return None  # A changing transposition cannot be recovered from the stored range.
        for note in notes:
            note.pitch += shift

    return part, timeline, notes


def vocal_candidates(database, song, score_id, part_id, focus=None):
    loaded = load_vocal_notes(database, song, score_id, part_id)
    if not loaded:
        return None
    part, timeline, notes = loaded
    threshold = upper_threshold(notes)
    found = passages(notes, threshold)
    if focus is not None and focus not in found:
        return None

    def location(note):
        return score_location(timeline, {"start": note.start})

    peak, low = found["peak"][0], found["low"][0]
    written_range = f"{pitches(low.pitch)}–{pitches(peak.pitch)} ({peak.pitch - low.pitch:g}반음)"
    sources, evidence, candidates, lines = [], [], [], []
    for kind, group in found.items():
        if focus is not None and kind != focus:
            continue
        first, last = group[0], group[-1]
        duration = round(last.release - first.onset, 3)
        name = FOCUSES[kind]
        heights = [n.pitch for n in group]
        facts = {"후보": name, "시작": location(first), "마지막 음 시작": location(last),
                 "이어지는 음표 수(붙임줄 합산)": len(group), "쉼표 없이 이어지는 시간(초)": duration,
                 "구간 음역": [pitches(min(heights)), pitches(max(heights))],
                 "해당 보컬 악보 전체 음역": written_range}
        if kind in ("tessitura", "sustain"):
            facts["곡 내 높은 음역 기준"] = f"음 길이로 가중한 75백분위 {pitches(threshold)} 이상"
        if kind == "leap":
            facts.update({"도약": f"{pitches(first.pitch)} → {pitches(last.pitch)}",
                          "도약 방향과 크기": leap_size(last.pitch - first.pitch),
                          "이동 반음 수": abs(last.pitch - first.pitch), "두 음의 시작 간격(초)": round(first.duration, 3)})
        if len(group) > 1:
            matches = matched_starts(notes, group)
            facts["음정과 음 길이가 같은 구절 수(본 구간 포함)"] = len(matches)
            facts["같은 구절 시작 위치 일부"] = [location(n) for n in matches[:4]]
        else:
            same = [n for n in notes if n.lane == first.lane and n.pitch == first.pitch
                    and round(n.duration, 3) == duration]
            facts["같은 성부에서 높이와 길이가 같은 단음 수(본 음 포함)"] = len({n.onset for n in same})
            facts["해당 단음 시작 위치 일부"] = list(dict.fromkeys(location(n) for n in same))[:4]
        candidates.append({"focus": [kind], **facts})
        if focus:
            facts["악보 전체 최고음"] = f"{pitches(peak.pitch)} · {location(peak)} · {round(peak.duration, 3)}초"
            facts["악보 전체 최저음"] = f"{pitches(low.pitch)} · {location(low)}"
            facts["해석 범위"] = "옥타브는 이 판본의 악보 기준. 실제 발성, 호흡 위치, 개인별 음역과 난이도는 미측정."
            facts["판본"] = part.edition["edition_title"]
            facts.update(phrase_context(notes, group, location))
        ref = f"[{len(sources)+1}]"
        note_range = "–".join(dict.fromkeys(facts["구간 음역"]))
        summary = f"**{location(first)}** · {name} · {note_range} · 음 {len(group)}개 · {duration}초"
        if focus in ("peak", "low"):
            summary += f" · 보컬 악보 전체 음역 {written_range}"
        span = {"start": first.start, "end": last.end}
        sources.append({"id": song["id"], "title": song["title"], "label": f"{ref} 보컬 · {name} · {location(first)}",
                        "clip": {"score_id": part.edition["score_id"], "spans": [span],
                                 "vocal_part": part.edition["part_id"]},
                        "vocal_pattern": vocal_pattern(group, part.edition["edition_title"])})
        lines.append(f"{summary} {ref}")
        item = {"citation": ref, "text": summary, "data": facts}
        if len(group) == 1:
            # Keep the pitch-only count for MCP. A shorter occurrence of the
            # same pitch cannot substantiate a repeated long held note.
            if kind == "sustain":
                item["agent_facts"] = facts.copy()
            facts["곡 전체에서 같은 높이의 음 시작 횟수"] = len({n.onset for n in notes if n.pitch == first.pitch})
        evidence.append(item)
    return {"answer": "\n\n".join(lines), "mode": "score_section", "insufficient": False, "song_scores": [song],
            "sources": sources, "evidence": evidence, **({"candidates": candidates} if focus is None else {}),
            "part_scope": {"song": song["id"], "part": "vocals", "score_id": part.edition["score_id"],
                           "part_id": part.edition["part_id"], "edition": part.edition["edition_title"]}}
