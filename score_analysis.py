import json
import re
import unicodedata
import zlib
from collections import defaultdict

from score_notation import MeasureClock, bar_label, midi_pitch, number, part_metadata


ANALYSIS_VERSION = 1
TEMPO_UNITS = {"whole": 4, "half": 2, "quarter": 1, "eighth": 0.5, "16th": 0.25, "32nd": 0.125}
PART_LABELS = {"drums": "드럼", "vocals": "보컬", "guitar": "기타", "bass": "베이스", "piano": "건반", "keyboard": "건반"}


def pack(value):
    return zlib.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode(), 1)


def unpack(value):
    return json.loads(zlib.decompress(value))


def lyric_key(text):
    return "".join(char for char in unicodedata.normalize("NFC", text).casefold() if char.isalnum())


def quarter_tempo(event):
    sound = event.get("sound") or {}
    if sound.get("timeOnly") and "1" not in re.findall(r"\d+", str(sound["timeOnly"])):
        return 0
    tempo = number(sound.get("tempo"))
    if tempo > 0:
        return tempo
    for direction in event.get("directionTypes") or []:
        if direction.get("type") != "metronome":
            continue
        value = direction.get("value") or {}
        rate = value.get("perMinute")
        if isinstance(rate, str) and re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", rate):
            rate = float(rate)
        unit = TEMPO_UNITS.get(value.get("beatUnit"), 0)
        dots = number(value.get("beatUnitDots"), int(bool(value.get("beatUnitDot"))))
        if number(rate) > 0 and unit:
            return rate * unit * (2 - 2 ** -max(0, dots))
    return 0


def measure_timeline(model):
    defaults = model.get("defaults") or {}
    clock = MeasureClock()
    clock.apply(defaults)
    tempo = number(defaults.get("tempo"))
    timeline = []
    for index, bar in enumerate(model["parts"][0]["measures"]):
        clock.apply(bar.get("attributes") or {})
        events = bar.get("events") or []
        quarters = clock.duration(bar, events) / clock.divisions
        changes = {}
        for event in events:
            if event.get("type") == "direction":
                at = number(event.get("offset")) / clock.divisions
                rate = quarter_tempo(event)
                if rate > 0 and 0 <= at <= quarters:
                    changes[at] = rate
        if not changes and number(bar.get("tempo")) > 0:
            changes[0] = bar["tempo"]
        opening = changes.pop(0, tempo)
        changes[0] = opening
        segments = []
        seconds = 0 if opening else None
        previous = 0
        for offset, bpm in sorted(changes.items()):
            if seconds is not None:
                seconds += (offset - previous) * 60 / opening
            segments.append((offset, seconds, bpm))
            previous, opening = offset, bpm
        if seconds is not None:
            seconds += (quarters - previous) * 60 / opening
        if opening:
            tempo = opening
        timeline.append({"label": bar_label(bar, index), "quarters": quarters, "beat_quarters": 4 / clock.beat_type,
                         "seconds": seconds, "segments": segments})
    return timeline


def time_at(bar, quarter):
    if not 0 <= quarter <= bar["quarters"] + 1e-7:
        return None
    for offset, seconds, bpm in reversed(bar["segments"]):
        if quarter >= offset:
            return seconds + (quarter - offset) * 60 / bpm if seconds is not None and bpm else None
    return None


def note_position(part, bar, quarter, event_id=None):
    return {"part_id": part, "bar": bar, "q": quarter, "note_id": event_id}


def evidence_span(first, last):
    return {"start": first["loc"], "end": last["end"]}


def written_shift(transpose):
    transpose = transpose or {}
    return number(transpose.get("chromatic")) + 12 * number(transpose.get("octaveChange"))


def part_notes(part, metadata, model, timeline):
    clock = MeasureClock()
    clock.apply(model.get("defaults") or {})
    shift = written_shift(metadata.get("transpose"))
    elapsed = 0
    notes = []
    for index, measure in enumerate(part["measures"]):
        clock.apply(measure.get("attributes") or {})
        if (measure.get("attributes") or {}).get("transpose") is not None:
            shift = written_shift(measure["attributes"]["transpose"])
        bar = timeline[index] if index < len(timeline) else None
        events = sorted(measure.get("events") or [], key=lambda event: number(event.get("offset")))
        for event in events:
            if event.get("type") == "attributes-change" and event.get("transpose") is not None:
                shift = written_shift(event["transpose"])
            if (event.get("type") != "note" or event.get("isRest") or event.get("isCue")
                    or event.get("isGrace") or event.get("grace") or number(event.get("duration")) <= 0):
                continue
            quarter = number(event.get("offset")) / clock.divisions
            duration = number(event["duration"]) / clock.divisions
            relative = time_at(bar, quarter) if bar and quarter < bar["quarters"] else None
            pitch = midi_pitch(event.get("pitch")) if not event.get("unpitched") else None
            clipped_end = min(quarter + duration, bar["quarters"]) if bar else quarter + duration
            notes.append({
                "loc": note_position(part["id"], index, quarter, event.get("id")),
                "end": note_position(part["id"], index, clipped_end),
                "seconds": elapsed + relative if elapsed is not None and relative is not None else None,
                "pitch": pitch + shift if pitch is not None else None,
                "attack": not (event.get("tie") or {}).get("stop"),
                "lyrics": event.get("lyrics") or event.get("lyric") or [],
            })
        elapsed = elapsed + bar["seconds"] if elapsed is not None and bar and bar["seconds"] is not None else None
    return notes


def busiest_second(notes):
    if not notes or any(note["seconds"] is None for note in notes):
        return None
    best = (0, 0, 0)
    left = 0
    for right, note in enumerate(notes):
        while left < right and note["seconds"] - notes[left]["seconds"] >= 1 - 1e-8:
            left += 1
        count = right - left + 1
        if count > best[0]:
            best = count, left, right
    count, left, right = best
    return {"count": count, "evidence": evidence_span(notes[left], notes[right])}


def summarize_part(notes, instrument):
    if instrument == "vocals":
        pitched = [note for note in notes if note["pitch"] is not None]
        if pitched:
            high = max(pitched, key=lambda note: note["pitch"])
            return {"highest": high["pitch"], "lowest": min(note["pitch"] for note in pitched),
                    "evidence": evidence_span(high, high)}
        return None
    attacks = [note for note in notes if note["attack"]]
    if instrument == "drums":
        return busiest_second(attacks)
    if not attacks:
        return None
    groups = defaultdict(list)
    for note in attacks:
        loc = note["loc"]
        groups[loc["bar"], round(loc["q"], 8)].append(note)
    simultaneous = max(len({note["pitch"] for note in group if note["pitch"] is not None}) for group in groups.values())
    peak = busiest_second([group[0] for group in groups.values()])
    return {**peak, "simultaneous": simultaneous} if peak else None


def lyric_streams(notes, instrument):
    verses = {}
    for note in notes:
        items = note["lyrics"] if isinstance(note["lyrics"], list) else [note["lyrics"]]
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                continue
            text = lyric_key(item["text"])
            if not text:
                continue
            key = str(item.get("number") or "1")
            verse = verses.setdefault(key, {"text": "", "notes": [], "instrument": instrument})
            start = len(verse["text"])
            verse["text"] += text
            verse["notes"].append((start, len(verse["text"]), note["loc"], note["end"]))
    return list(verses.values())


def analyze_model(model, reference):
    if not model.get("parts") or not model["parts"][0].get("measures"):
        raise ValueError("악보 타임라인에 마디가 없어요.")
    timeline = measure_timeline(model)
    metadata = part_metadata(model, reference)
    summaries, streams = [], []
    for part in model["parts"]:
        info = metadata.get(part["id"], {})
        instrument = info.get("instrument") or part.get("instrument") or ""
        notes = part_notes(part, info, model, timeline)
        if instrument in PART_LABELS:
            metrics = summarize_part(notes, instrument)
            if metrics:
                summaries.append({"part_id": part["id"], "name": info.get("name") or part.get("name") or PART_LABELS[instrument],
                                  "instrument": instrument, **metrics})
        streams.extend(lyric_streams(notes, instrument))
    streams.sort(key=lambda stream: stream["instrument"] != "vocals")
    return json.dumps(summaries, ensure_ascii=False), pack(timeline), pack(streams)


def lyric_occurrences(streams, phrases):
    candidates = []
    for verse in streams:
        text = verse["text"]
        if not all(phrase in text for phrase in phrases):
            continue
        target = phrases[0]
        for match in re.finditer(re.escape(target), text):
            matched = [row for row in verse["notes"] if row[0] < match.end() and row[1] > match.start()]
            if matched:
                candidates.append({"start": matched[0][2], "end": matched[-1][3]})
    return candidates
