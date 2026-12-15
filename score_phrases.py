import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from itertools import accumulate, combinations
from urllib.parse import quote

from score_analysis import lyric_key, measure_timeline, note_position, part_notes
from score_notation import MeasureClock, number, part_metadata
from song_source import SongSource


SECTION_WORDS = re.compile(
    r"(?:intro|outro|verse|pre[\s-]*chorus|(?:(?:final|last)\s+)?chorus|post[\s-]*chorus|bridge|"
    r"interlude|instrumental(?: break)?|breakdown|solo|coda|refrain|hook|highlight|climax|"
    r"전주|간주|후주|벌스|후렴(?:구)?|코러스|훅|하이라이트|클라이맥스|브리지)(?:\s+[\dA-Z]+)?",
    re.IGNORECASE,
)
LABEL_SUFFIX = r"(?:\s*(?:[#:\-]\s*)?\d+|\s+\([a-z0-9]+\)|\s+[a-z])?"
INTRO_LABEL = re.compile(r"(?:intro(?:duction)?|인트로|전주|도입부)" + LABEL_SUFFIX)
CHORUS_LABEL = re.compile(
    r"(?:(?:final|last|double|마지막)\s+)?(?:chorus|refrain|hook|코러스|후렴구?|훅|리프레인)" + LABEL_SUFFIX,
)
HIGHLIGHT_LABEL = re.compile(r"(?:highlight|climax|하이라이트|클라이맥스)" + LABEL_SUFFIX)
LABEL_BRACKETS = {"[": "]", "(": ")", "{": "}", "【": "】", "〈": "〉", "「": "」"}
MIN_REFRAIN_NOTES = 16
MIN_LYRIC_VARIANTS = 8


def position(loc):
    return loc["bar"], loc["q"]


def named_section(label):
    label = " ".join(unicodedata.normalize("NFKC", label).casefold().split())
    if label and LABEL_BRACKETS.get(label[0]) == label[-1]:
        label = label[1:-1].strip()
    label = label.rstrip(":").rstrip()
    if INTRO_LABEL.fullmatch(label):
        return "intro"
    if CHORUS_LABEL.fullmatch(label):
        return "chorus"
    if HIGHLIGHT_LABEL.fullmatch(label):
        return "highlight"
    return None


def lyric_openings(streams, lyrics, span):
    lines = {lyric_key(line) for item in lyrics for line in item["text"].splitlines()
             if not (line.strip().startswith("[") and line.strip().endswith("]"))}
    lines.discard("")
    if not lines:
        return []

    opening, closing = span["start"], span["end"]
    openings = {}
    for verse in streams:
        notes = verse["notes"]
        anchor = next((row[0] for row in notes
                       if row[2]["part_id"] == opening.get("part_id")
                       and row[2]["note_id"] == opening.get("note_id")
                       and position(row[2]) == position(opening)), None)
        if anchor is None:
            continue
        by_start = {row[0]: row[2] for row in notes}
        by_end = {row[1]: row[3] for row in notes}
        text = verse["text"]
        for line in lines:
            at = text.find(line, max(0, anchor - len(line) + 1))
            while 0 <= at <= anchor:
                end = at + len(line)
                loc, line_end = by_start.get(at), by_end.get(end)
                if loc is not None and line_end is not None and position(line_end) >= position(closing):
                    openings[position(loc)] = loc
                at = text.find(line, at + 1)
    # An editorial line must have one identifiable beginning around this occurrence.
    if len(openings) != 1:
        return []
    return [{"loc": next(iter(openings.values())), "kind": "lyric"}]


def score_marks(model):
    parts = part_metadata(model, {"parts": []})
    defaults = model.get("defaults") or {}
    sections = {}
    slurs = []
    for part in model["parts"]:
        clock = MeasureClock()
        clock.apply(defaults)
        vocal = (parts.get(part["id"], {}).get("instrument") or part.get("instrument")) in {"vocals", "vocal"}
        active = {}
        for index, bar in enumerate(part["measures"]):
            clock.apply(bar.get("attributes") or {})
            events = sorted(bar.get("events") or [], key=lambda event: number(event.get("offset")))
            bar_end = clock.duration(bar, events) / clock.divisions
            for event in events:
                at = number(event.get("offset")) / clock.divisions
                loc = note_position(part["id"], index, at, event.get("id") if event.get("type") == "note" else None)
                if event.get("type") == "direction" and 0 <= at <= bar_end:
                    for direction in event.get("directionTypes") or []:
                        label = direction.get("value")
                        if isinstance(label, str):
                            label = label.strip()
                            kind = direction.get("type")
                            if label and (kind == "rehearsal" or (
                                    kind == "words" and (named_section(label) or SECTION_WORDS.fullmatch(label)))):
                                sections.setdefault(position(loc), {"loc": loc, "kind": "section", "label": label})
                if not vocal or event.get("type") != "note" or event.get("isRest") or event.get("isCue"):
                    continue
                if event.get("isGrace") or event.get("grace"):
                    continue
                slur_marks = event.get("slurs") or []
                for mark in sorted(slur_marks, key=lambda item: item.get("type") == "start"):
                    key = (event.get("staff"), event.get("voice"), mark.get("number") or 1)
                    if mark.get("type") == "start":
                        active[key] = loc
                    elif mark.get("type") == "stop":
                        start = active.pop(key, None)
                        if start is not None and position(start) < position(loc):
                            end = note_position(part["id"], index, min(bar_end, at + number(event.get("duration")) / clock.divisions))
                            slurs.append({"loc": start, "end": end, "kind": "slur"})
    return tuple(sections.values()), tuple(slurs)


def _read_score_model(base_url, song_id, score_id, model_sha):
    song = quote(song_id, safe="")
    score = quote(score_id, safe="")
    reference = {"song_id": song_id, "score_id": score_id, "model_sha": model_sha,
                 "model_path": f"/api/v1/songs/{song}/scores/{score}/model"}
    return SongSource(base_url).fetch_score_model(reference, timeout=5, attempts=1)


@lru_cache(maxsize=32)
def fetch_score_marks(base_url, song_id, score_id, model_sha):
    return score_marks(_read_score_model(base_url, song_id, score_id, model_sha))


def vocal_lyric_sequences(model, timeline):
    bar_starts = [0, *accumulate(bar["quarters"] for bar in timeline)]
    metadata = part_metadata(model, {"parts": []})
    for part in model["parts"]:
        info = metadata.get(part["id"], {})
        if (info.get("instrument") or part.get("instrument")) not in {"vocals", "vocal"}:
            continue
        verses = defaultdict(list)
        for note in part_notes(part, info, model, timeline):
            loc = note["loc"]
            if not note["attack"] or note["pitch"] is None or loc["bar"] >= len(timeline):
                continue
            lyrics = note["lyrics"] if isinstance(note["lyrics"], list) else [note["lyrics"]]
            onset = bar_starts[loc["bar"]] + loc["q"]
            for lyric in lyrics:
                if isinstance(lyric, dict) and isinstance(lyric.get("text"), str) and lyric_key(lyric["text"]):
                    verses[str(lyric.get("number") or "1")].append((lyric_key(lyric["text"]), note["pitch"], onset, loc))
        for verse in verses.values():
            if all(left[2] < right[2] for left, right in zip(verse, verse[1:])):
                yield verse


def vocal_repeats(notes):
    def fingerprint(start, index):
        lyric, pitch, onset, _ = notes[index]
        return lyric, pitch, round(onset - notes[start][2], 7)

    positions = defaultdict(list)
    for start in range(len(notes) - MIN_REFRAIN_NOTES + 1):
        limit = start + MIN_REFRAIN_NOTES
        if len({note[0] for note in notes[start:limit]}) >= MIN_LYRIC_VARIANTS:
            signature = tuple(fingerprint(start, index) for index in range(start, limit))
            positions[signature].append(start)

    groups = defaultdict(set)
    for starts in positions.values():
        for left, right in combinations(starts, 2):
            if right - left < MIN_REFRAIN_NOTES:
                continue
            length = MIN_REFRAIN_NOTES
            while (left + length < right and right + length < len(notes)
                   and fingerprint(left, left + length) == fingerprint(right, right + length)):
                length += 1
            if any(notes[start + length - 1][3]["bar"] - notes[start][3]["bar"] < 2 for start in (left, right)):
                continue
            signature = tuple(fingerprint(left, index) for index in range(left, left + length))
            groups[signature].update((left, right))

    strongest = max(map(len, groups), default=0)
    candidates = [starts for signature, starts in groups.items() if len(signature) == strongest]
    if len(candidates) != 1:
        return ()
    return tuple({"loc": notes[start][3], "matched_notes": strongest} for start in sorted(candidates[0]))


@lru_cache(maxsize=32)
def fetch_vocal_refrains(base_url, song_id, score_id, model_sha):
    model = _read_score_model(base_url, song_id, score_id, model_sha)
    timeline = measure_timeline(model)
    candidates = [vocal_repeats(verse) for verse in vocal_lyric_sequences(model, timeline)]
    strongest = max((group[0]["matched_notes"] for group in candidates if group), default=0)
    best = [group for group in candidates if group and group[0]["matched_notes"] == strongest]
    if not best or any(group != best[0] for group in best[1:]):
        return ()
    return best[0]


def notated_openings(base_url, song_id, score_id, model_sha, span):
    try:
        sections, slurs = fetch_score_marks(base_url, song_id, score_id, model_sha)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, EOFError):
        return []
    opening, closing = span["start"], span["end"]
    target = position(opening)
    covered = [mark for mark in slurs if mark["loc"]["part_id"] == opening.get("part_id")
               and position(mark["loc"]) <= target and position(mark["end"]) >= position(closing)]
    preceding = [mark for mark in sections if position(mark["loc"]) <= target]
    # Of overlapping slurs, try the closest opening first. Only the current section can contain the evidence.
    return sorted(covered, key=lambda mark: position(mark["loc"]), reverse=True) + sorted(
        preceding, key=lambda mark: position(mark["loc"]), reverse=True
    )[:1]
