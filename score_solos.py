"""Locate marked solos, isolated playing and foreground phrases with sparse backing."""
import os
import re
import unicodedata
import zlib
from functools import lru_cache
from itertools import groupby
from statistics import median

from drum_passages import timed_onsets
from score_analysis import ANALYSIS_VERSION, PART_LABELS, note_position, time_at, unpack
from score_notation import MeasureClock, number
from score_phrases import _read_score_model
from score_retrieval import PART_ALIASES, Part, empty, evidence_result, note_onsets
from score_vectors import FEATURE_VERSION
from song_score_sections import SCORE_READ_ERRORS


# These are printed staff/section abbreviations, never patterns for user requests.
STAFF_NAMES = {
    "drums": {"드럼", "드럼셋", "drums", "drum", "drumkit", "drumset", "dr"},
    "guitar": {"기타", "일렉기타", "guitar", "electricguitar", "acousticguitar", "gtr", "gt", "eg", "ag"},
    "bass": {"베이스", "베이스기타", "bass", "bassguitar", "electricbass", "bs"},
    "piano": {"피아노", "건반", "키보드", "piano", "keyboard", "keys", "key", "pf"},
    "vocals": {"보컬", "vocal", "vocals", "vox", "vo"},
    "violin": {"바이올린", "violin", "vn", "vln"},
    "viola": {"비올라", "viola", "vla"},
    "cello": {"첼로", "cello", "vc"},
}


def _key(label):
    return "".join(c for c in unicodedata.normalize("NFKC", label).casefold() if c.isalnum())


@lru_cache(maxsize=32)
def _solo_marks(base, song_id, score_id, model_sha):
    """Read both rehearsal and free text directions, including marks on another staff."""
    model = _read_score_model(base, song_id, score_id, model_sha)
    marks = set()
    for staff in model["parts"]:
        clock = MeasureClock()
        clock.apply(model.get("defaults") or {})
        for index, measure in enumerate(staff["measures"]):
            clock.apply(measure.get("attributes") or {})
            for event in measure.get("events") or []:
                if event.get("type") != "direction":
                    continue
                q = number(event.get("offset")) / clock.divisions
                for direction in event.get("directionTypes") or []:
                    label = direction.get("value")
                    if direction.get("type") not in {"words", "rehearsal"} or not isinstance(label, str):
                        continue
                    parsed = re.fullmatch(r"(.+?)(?:solo|솔로|독주)\d*|(?:solo|솔로|독주)(.+)", _key(label))
                    if parsed:
                        marks.add((index, q, parsed[1] or parsed[2], label.strip()))
    return sorted(marks)


def _ensembles(database, song, score_id):
    # Retain even missing staves. No bar in the index is not evidence of a rest.
    with database.connection() as conn:
        rows = conn.execute("""
            SELECT p.*, m.model_sha, m.title AS edition_title,
                   CASE WHEN b.bar_index = 0 THEN a.timeline END AS timeline,
                   b.bar_index, b.bar_label, b.divisions, b.meter_beats, b.meter_beat_type,
                   b.duration, b.rhythm_vector, b.percussion_vector, b.event_timing
            FROM score_parts p JOIN score_models m USING(song_id, score_id)
            JOIN score_analyses a USING(song_id, score_id)
            LEFT JOIN score_bars b USING(song_id, score_id, part_id)
            WHERE p.song_id=? AND m.feature_version=? AND a.version=? AND (? IS NULL OR p.score_id=?)
            ORDER BY p.score_id, p.part_id, b.bar_index""",
            (song["id"], FEATURE_VERSION, ANALYSIS_VERSION, score_id, score_id)).fetchall()
    for _, edition in groupby(rows, lambda r: r["score_id"]):
        parts = []
        for _, staff in groupby(edition, lambda r: r["part_id"]):
            bars = list(staff)
            parts.append(Part(song, bars[0], bars))
        yield parts


def _plays(bar, q=0):
    if not any(zlib.decompress(bar["rhythm_vector"])[::2]):
        return False
    if q == 0:
        return True
    return any(e.get("offset", 0) >= q * bar["divisions"] for e, _ in note_onsets(bar))


def _rests(bar, other):
    # The second rhythm channel also encodes notes held over the bar line.
    if (bar["bar_label"] != other["bar_label"] or bar["duration"] * other["divisions"] !=
            other["duration"] * bar["divisions"] or any(zlib.decompress(other["rhythm_vector"]))):
        return False
    covered = 0
    for event in sorted(unpack(other["event_timing"]), key=lambda e: e.get("offset", 0)):
        start = event.get("offset", 0)
        if event.get("isRest") and start <= covered:
            covered = max(covered, start + event.get("duration", 0))
    return covered >= other["duration"]


def _isolated(target, ensemble):
    others = [staff for staff in ensemble if staff is not target]
    if not any(any(_plays(bar) for bar in staff.rows) for staff in others):
        return
    def alone(i):
        row = target.rows[i]
        return _plays(row) and all(i < len(staff.rows) and _rests(row, staff.rows[i]) for staff in others)

    for isolated, bars in groupby(range(len(target.rows)), alone):
        if isolated:
            start, *remaining = bars
            # One isolated accent, even a simultaneous chord, is not a passage.
            if remaining or len({e.get("offset", 0) for e, _ in note_onsets(target.rows[start])}) > 1:
                yield start, len(remaining) + 1


def _solo_description(database, song_id, part):
    """Search the song's indexed liner notes, never the user's wording or lyrics."""
    names = [re.escape(name) for name in STAFF_NAMES.get(part, ()) if len(name) >= 2]
    if not names:
        return None
    mention = re.compile(r"(?:" + "|".join(names) + r")(?:의)?\s*(?:솔로|독주|solo\b)", re.I)
    with database.connection() as conn:
        rows = conn.execute("""SELECT position, text FROM song_passages
            WHERE song_id=? AND source='description' AND kind!='discussion' ORDER BY position""", (song_id,)).fetchall()
    for row in rows:
        sentences = re.split(r"(?<=[.!?])\s+|\n+", row["text"].replace("*", ""))
        for index, sentence in enumerate(sentences):
            match = mention.search(sentence)
            if match and not re.search(r"없|아니|아닌|않|\b(?:no|not)\b", sentence, re.I):
                excerpt = " ".join(sentences[index:index + 2]).strip()
                return {"문단": row["position"], "설명": excerpt[:280]}
    return None


def _activity(bar, backing):
    """Count occupied rhythm slots for screening, then verify sparse backing at native resolution."""
    if any(b["bar_label"] != bar["bar_label"] or b["duration"] * bar["divisions"] !=
           bar["duration"] * b["divisions"] for b in backing):
        return None
    grids = [zlib.decompress(b["rhythm_vector"]) for b in [bar, *backing]]
    # An empty/missing staff must not masquerade as silence. A written tie
    # contributes sustained sound, but never a new attack.
    if any(not any(grid) and not _rests(bar, b) for b, grid in zip([bar, *backing], grids)):
        return None
    occupied = [{i for i, v in enumerate(grid[::2]) if v} for grid in grids]
    beats = bar["meter_beats"]
    played, accents = len(occupied[0]), len(set.union(*occupied[1:]))
    if played >= 2 * beats and accents <= 1:
        played = len({e.get("offset", 0) for e, _ in note_onsets(bar)})
        accents = len({e.get("offset", 0) / b["divisions"] for b in backing for e, _ in note_onsets(b)})
    return played, accents, beats


def _featured_phrases(target, ensemble, documented):
    """Compare repeated foreground measures to the adjoining ensemble responses."""
    others = [p for p in ensemble if p is not target]
    if not others or any(len(p.rows) != len(target.rows) for p in others):
        return
    activity = [_activity(bar, [p.rows[i] for p in others]) for i, bar in enumerate(target.rows)]
    groups = []
    for i, counts in enumerate(activity):
        if not counts:
            continue
        played, accents, beats = counts
        if played < 2 * beats or accents > 1:
            continue
        if not groups or i - groups[-1][-1][0] > 2 or activity[i - 1] is None:
            groups.append([])
        groups[-1].append((i, played, accents))
    for group in groups:
        if len(group) < 2:
            continue
        if not documented:
            # A constant backing groove over slow chords is not a solo. Look
            # for a local exchange: the target gets busier as the band recedes.
            first, last = group[0][0], group[-1][0]
            replies = [n / beats for row in activity[max(0, first - 1):last + 2] if row
                       for n, accents, beats in [row] if accents > 1]
            if not replies or median(n / activity[i][2] for i, n, _ in group) <= median(replies):
                continue
        yield group


def _featured_result(target, group, instrument, description):
    first = group[0][0]
    row = target.rows[first]
    locations = "·".join(target.rows[i]["bar_label"] for i, _, _ in group)
    counts = [n for _, n, _ in group]
    attacks = (f"마디당 {counts[0]}개" if len(set(counts)) == 1 else
               "각각 " + "·".join(map(str, counts)) + "개")
    accents = {n for _, _, n in group}
    backing = ("한 번뿐이에요" if accents == {1} else "없어요" if accents == {0} else "많아야 한 번이에요")
    comparison = (f"{locations}마디에서 {instrument} 소리가 새로 나는 시점은 {attacks}예요. "
                  f"나머지 파트를 모두 합쳐도 새 음이 시작되는 시점은 마디당 {backing}.")
    facts = {"basis": "accompanied_candidate", "추천 시작 후보": target.label(first),
             "마디별 비교": comparison, "측정 기준": "동시음을 묶은 시점 수. 다른 파트의 유지음이 있을 수 있음.",
             "표기": "정확한 솔로 시작 표기 미확인"}
    label = f"{instrument} 솔로 후보"
    if description:
        facts["곡 설명"] = description
        label = f"곡 설명 {description['문단']}문단 · {label}"
    else:
        facts["판단 근거"] = "주변 합주 마디보다 해당 악기의 연주가 촘촘해지고 다른 파트의 새 음이 줄어드는 패턴이 반복됨"
    summary = f"**{target.label(first)}**부터 들어보세요. 악보에서 찾은 {instrument} 솔로 후보예요. " + comparison
    result = evidence_result([(target, first, 1, label, facts, summary)])
    source = result["sources"][0]
    if description:
        source["section"] = "description"
    source["clip"]["spans"][0]["end"] = note_position(row["part_id"], first, row["duration"] / row["divisions"])
    return result


def _regular_run(events, bar):
    """Longest evenly spaced sequence within one bar. Ties favor the faster sequence."""
    gaps = (round(1000 * (b.seconds - a.seconds)) for a, b in zip(events, events[1:]))
    best, index = None, 0
    for ms, group in groupby(gaps):
        size = sum(1 for _ in group) + 1
        if size >= 3 and ms > 0 and (not best or (size, -ms) > (best["onsets"], -best["interval_ms"])):
            run = events[index:index + size]
            voices = ["+".join(group) for group, _ in groupby(sorted(e.voices) for e in run)]
            best = {"onsets": size, "interval_ms": ms, "sequence": voices[:12],
                    "beat": round(1 + run[0].start["q"] / bar["beat_quarters"], 4)}
        index += size - 1
    return best


def _solo_metrics(target, indices, q):
    timeline = unpack(target.edition["timeline"])
    if len(timeline) != len(target.rows) or any((b["seconds"] or 0) <= 0 for b in timeline):
        return None, None
    events, bounds = timed_onsets(target.rows, timeline)
    if not events:
        return None, None
    # Compare only played bars outside the selected set in the very same part.
    selected = set(indices)
    others = [(bounds[i+1] - bounds[i]) / b["seconds"] for i, b in enumerate(timeline)
              if i not in selected and bounds[i+1] > bounds[i]]
    drums = target.edition["instrument"] == "drums"
    pattern, rows, rates, tempos = None, [], [], set()
    for i in indices:
        bar = timeline[i]
        start = q if i == indices[0] else 0
        elapsed = time_at(bar, start)
        group = [e for e in events[bounds[i]:bounds[i+1]] if e.start["q"] >= start]
        if not group or elapsed is None or elapsed >= bar["seconds"]:
            return None, None
        seconds = bar["seconds"] - elapsed
        rates.append(len(group) / seconds)
        segments = bar["segments"]
        ends = [s[0] for s in segments[1:]] + [bar["quarters"]]
        tempos.update(bpm for (at, _, bpm), end in zip(segments, ends) if end > max(start, at))
        item = {"bar": bar["label"], "seconds": round(seconds, 4), "onsets": len(group),
                "onsets_per_second": round(rates[-1], 2), "regular_run": _regular_run(group, bar)}
        if drums:
            item.update(hits=sum(len(e.voices) for e in group),
                        simultaneous_onsets=sum(len(e.voices) > 1 for e in group),
                        kit_changes=sum(set(a.voices) != set(b.voices) for a, b in zip(group, group[1:])))
            if not pattern:
                origin = sum(b["seconds"] for b in timeline[:i]) + elapsed
                pattern = {"window": f"{target.label(i)} {seconds:.2f}초", "duration": seconds,
                           "edition": target.edition["edition_title"],
                           "onsets": [(round(e.seconds - origin, 6), e.voices) for e in group]}
        rows.append(item)
    comparison = {"other_active_bars": len(others), "median_onsets_per_second": round(median(rates), 2)}
    if others:
        comparison.update(other_median_onsets_per_second=round(median(others), 2),
                          ratio=round(median(rates) / median(others), 2))
    return {"bars": rows, "quarter_bpm": sorted(tempos), "comparison": comparison}, pattern


def _assessment(data, drums):
    unit = "타점" if drums else "회"
    compare = data["comparison"]
    bpm = data["quarter_bpm"]
    tempo = f"악보 템포 {bpm[0]:g} BPM에서 " if len(bpm) == 1 else "악보 템포를 반영하면 "
    rate = compare["median_onsets_per_second"]
    measurement = f"{tempo}동시타를 하나로 세면 " if drums else f"{tempo}음이 시작되는 횟수는 "
    measurement += f"초당 {rate:g}{unit}이에요."
    if compare["other_active_bars"]:
        ratio = compare["ratio"]
        verdict = ("이 곡의 다른 구간보다 빠른 연주를 고르게 유지하기 까다로운 편이에요." if ratio > 1 else
                   "이 곡 안에서 연주 속도 부담은 비교적 낮아요." if ratio < 1 else
                   "연주 속도는 이 곡의 보통 수준이에요.")
        summary = (f"{verdict} {measurement} 같은 파트에서 연주가 있는 다른 {compare['other_active_bars']}개 마디의 "
                   f"중앙값(초당 {compare['other_median_onsets_per_second']:g}{unit})의 {ratio:g}배예요.")
    else:
        summary = f"{measurement} 비교할 다른 연주 마디가 없어 상대 난이도는 판단하기 어려워요."
    return summary


def _run_examples(bars):
    """Keep the bar, attack interval and actual kit sequence in a single record."""
    runs = [b for b in bars if b["regular_run"]]
    if not runs:
        return []
    fastest = min(runs, key=lambda b: b["regular_run"]["interval_ms"])
    examples = []
    for bar in ([runs[0], fastest] if runs[0] != fastest else [fastest]):
        run = bar["regular_run"]
        line = (f"**{bar['bar']}마디 {run['beat']:g}박부터** 약 {run['interval_ms']}ms 간격으로 "
                f"{run['onsets']}타점을 이어 가요.")
        if 1 < len(run["sequence"]) <= 5 and "미확인 타악기" not in "".join(run["sequence"]):
            line += " " + " → ".join(run["sequence"]) + " 순서로 옮겨 가며 간격을 유지해야 해요."
        examples.append(line)
    return examples


def _difficulty(result, target, indices):
    source, evidence = result["sources"][0], result["evidence"][0]
    facts = evidence["data"]
    span = source["clip"]["spans"][0]
    metrics, pattern = _solo_metrics(target, indices, span["start"]["q"])
    explicit = facts["basis"] == "explicit"
    location = (target.label(indices[0], len(indices)) if facts["basis"] == "isolated_candidate" else
                "·".join(target.rows[i]["bar_label"] for i in indices) + "마디")
    scope = f"{location} {facts['beat']:g}박부터 마디 끝까지" if explicit else location
    kind = "솔로 시작 부분" if explicit else "솔로 후보"
    if metrics:
        assessment = _assessment(metrics, pattern is not None)
        if pattern:
            source["drum_pattern"] = pattern
    else:
        metrics = {}
        assessment = "악보의 템포나 음표 시점이 불완전해 속도 기준으로 난이도를 비교하기 어려워요."
    facts["difficulty"] = {**metrics, "scope": scope, "assessment": assessment}
    summary = f"**{kind} · {scope}**\n\n{assessment}"
    evidence.update(text=summary, range=scope)
    if pattern:
        examples = _run_examples(metrics["bars"])
        if examples:
            # The full measures remain available to MCP clients. Give generation
            # the comparison only and attach exact runs to the cited answer.
            evidence["examples"] = examples
            evidence["agent_facts"] = {"basis": facts["basis"], "분석 구간": scope, "연주 부담": assessment}
            summary += "\n\n" + "\n".join("- " + line for line in examples)
    source["label"] = source["label"].rsplit(" · ", 1)[0] + " · " + scope
    result["answer"] = summary + " [1]"
    return result


def find_score_solo(database, song, part, *, score_id=None, part_id=None, focus="location"):
    instrument = PART_LABELS.get(part, part)
    title = f"〈{song['title']}〉"
    base = os.environ.get("SONG_SOURCE_BASE_URL", "").strip()
    found = False
    readable = True
    best = None
    featured = []
    description = _solo_description(database, song["id"], part)
    for ensemble in _ensembles(database, song, score_id):
        family = [p for p in ensemble if p.edition["instrument"] in PART_ALIASES.get(part, (part,))]
        selected = [p for p in family if part_id is None or p.edition["part_id"] == part_id]
        if not selected:
            continue
        found = True
        if any(row["bar_index"] != i for staff in ensemble for i, row in enumerate(staff.rows)):
            readable = False
            continue
        edition = selected[0].edition
        try:
            marks = _solo_marks(base, song["id"], edition["score_id"], edition["model_sha"]) if base else []
            readable = readable and bool(base)
        except SCORE_READ_ERRORS:
            marks, readable = [], False
        for index, q, name, label in marks:
            # A generic 'Solo' on the top staff does not identify the soloist.
            matching = [p for p in family if (name in STAFF_NAMES.get(part, ()) or name == _key(p.edition["name"]))
                        and index < len(p.rows) and 0 <= q < p.rows[index]["duration"] / p.rows[index]["divisions"]
                        and _plays(p.rows[index], q)]
            if len(matching) != 1 or matching[0] not in selected:
                continue
            target = matching[0]
            beat = 1 + q * target.rows[index]["meter_beat_type"] / 4
            where = f"{target.label(index)} {beat:g}박"
            summary = f"{title} {instrument} 솔로는 **{where}**에 ‘{label}’로 표시돼요."
            facts = {"basis": "explicit", "mark": label, "beat": beat}
            result = evidence_result([(target, index, 1, label, facts, summary)])
            result["sources"][0]["clip"]["spans"][0]["start"]["q"] = q
            return _difficulty(result, target, [index]) if focus == "difficulty" else result
        for target in selected:
            for start, length in _isolated(target, ensemble):
                if best is None or length > best[0]:
                    best = length, target, start, [p.edition["name"] for p in ensemble if p is not target]
            if not best:
                for group in _featured_phrases(target, ensemble, bool(description)):
                    featured.append((target, group))
    if not found:
        return empty(f"{title}에서 지정한 {instrument} 악보를 찾지 못했어요.")
    if best:
        length, target, start, resting = best
        summary = (f"{title} **{target.label(start, length)}**는 {instrument} 단독 연주 후보예요. "
                   f"악보에서 다른 {len(resting)}개 파트는 이 구간 내내 쉬어요. 솔로 표기는 확인하지 못했어요.")
        facts = {"basis": "isolated_candidate", "resting_parts": resting,
                 "resting_part_count": len(resting), "compared_part_count": len(resting) + 1}
        result = evidence_result([(target, start, length, "단독 연주 후보", facts, summary)])
        return _difficulty(result, target, range(start, start + length)) if focus == "difficulty" else result
    if featured:
        # For equally long exchanges, prefer the more active sequence. Keep
        # the other foreground measures available instead of discarding ties.
        target, group = max(featured, key=lambda pair: (len(pair[1]), sum(count for _, count, _ in pair[1])))
        result = _featured_result(target, group, instrument, description)
        alternatives = [[target.rows[i]["bar_label"] for i, _, _ in other] for staff, other in featured
                        if staff is target and other is not group]
        if alternatives:
            result["evidence"][0]["data"]["같은 파트의 다른 솔로 후보 마디"] = alternatives
            result["sources"][0]["practice_bars"] = [
                target.rows[i]["bar_label"] for staff, other in featured if staff is target for i, _, _ in other]
        return _difficulty(result, target, [i for i, _, _ in group]) if focus == "difficulty" else result
    if description:
        source = {"id": song["id"], "title": song["title"], "section": "description",
                  "label": f"[1] 곡 설명 · 문단 {description['문단']}", "playable": False}
        reason = "시작 마디를 확인하지 못해 해당 구간의 난이도를 비교하기 어려워요." if focus == "difficulty" else "시작 마디는 확인하지 못했어요."
        return {"answer": f"{title} 곡 설명에 {instrument} 솔로가 언급되지만 {reason} [1]",
                "mode": "score_section", "sources": [source], "song_scores": [song], "insufficient": False,
                "evidence": [{"citation": "[1]", "data": {"곡 설명": description, "시작 마디": "확인 불가"}}]}
    if not readable:
        return empty(f"{title} 악보의 구간 표기나 일부 마디를 읽지 못해 {instrument} 솔로 위치를 확인하기 어려워요.")
    return empty(f"{title} 악보에서 {instrument} 솔로 표기나 {instrument} 단독 연주 마디를 확인하지 못했어요. "
                 "반주가 있는 솔로는 이 자료만으로 위치를 특정하기 어려워요.")
