import json
import re
from collections import Counter, defaultdict
from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from score_analysis import ANALYSIS_VERSION, PART_LABELS, time_at, unpack
from score_notation import number, tablature_staves
from score_phrases import _read_score_model, lyric_openings, notated_openings


VISIT = re.compile(r"visit-(\d+)-source-(\d+)\|(.+)")
EPSILON = 1e-6


def playback_timetable(timetable):
    """Connect every forward interval on the same pass, including draft gaps.

    A missing match is not a rest. Keep both published times and let
    video_boundary interpolate all the score positions between them.
    """
    points = []
    previous = None
    for point in sorted(timetable.get("points") or [], key=lambda p: number(p.get("scoreSeconds"), -1)):
        score, video = number(point.get("scoreSeconds"), -1), number(point.get("videoSeconds"), -1)
        if score < 0 or video < 0:
            continue
        target = VISIT.fullmatch(str(point.get("targetId") or ""))
        if point.get("breakBefore") and previous:
            last_score, last_video, left, last_pass = previous
            forward = (left and target and int(target[1]) - int(left[1]) == int(target[2]) - int(left[2]) >= 0)
            final = point.get("targetId") == "score-end"
            if (score > last_score and video > last_video and
                    (final or (forward and last_pass == point.get("pass")))):
                point = {**point, "breakBefore": False}
        points.append(point)
        previous = score, video, target, point.get("pass")
    return {**timetable, "points": points}


def timetable_points(timetable):
    points = {}
    for item in timetable.get("points") or []:
        score = number(item.get("scoreSeconds"), -1)
        video = number(item.get("videoSeconds"), -1)
        if score >= 0 and video >= 0:
            previous = points.get(score)
            points[score] = (video, bool(item.get("breakBefore") or (previous and previous[1])))
    return points


def continuous_between(start, end, ordered, points):
    for index in range(bisect_right(ordered, start + EPSILON), bisect_right(ordered, end + EPSILON)):
        video, gap = points[ordered[index]]
        if gap or (index and video <= points[ordered[index - 1]][0]):
            return False
    return True


def bar_origins(timetable, timeline, points):
    """Locate bars on the score clock, preserving every interval between anchors."""
    starts, played = {}, {}
    score_end = None
    for point in timetable.get("points") or []:
        target = VISIT.fullmatch(str(point.get("targetId") or ""))
        score = number(point.get("scoreSeconds"), -1)
        if score < 0:
            continue
        if point.get("targetId") == "score-end":
            score_end = score
        if not target:
            continue
        visit, source = int(target[1]), int(target[2])
        if source >= len(timeline):
            continue
        played.setdefault(visit, set()).add(source)
        if target[3] == "beat:0":
            starts[visit, source] = score
        elif (visit, source) not in starts and re.fullmatch(r"beat:\d+(?:\.\d+)?", target[3]):
            bar = timeline[source]
            offset = time_at(bar, float(target[3][5:]) * bar.get("beat_quarters", 1))
            if offset is not None:
                starts[visit, source] = score - offset

    ordered = sorted(starts.items())
    if ordered and score_end is not None:
        (visit, source), _ = ordered[-1]
        ordered.append(((visit + len(timeline) - source, len(timeline)), score_end))

    # Each bar uses a score-clock origin and scale. The common case has
    # scale 1. Rounded or stretched source times must still meet at the next anchor.
    origins = {key: (start, 1.0) for key, start in starts.items()}
    score_points = sorted(points)
    for ((visit, source), start), ((next_visit, next_source), end) in zip(ordered, ordered[1:]):
        distance = next_visit - visit
        if distance < 1 or distance != next_source - source or end <= start:
            continue
        if any(played.get(visit + step, {source + step}) != {source + step} for step in range(distance + 1)):
            continue
        if not continuous_between(start, end, score_points, points):
            continue
        durations = [bar["seconds"] for bar in timeline[source:next_source]]
        if not all((duration or 0) > 0 for duration in durations):
            continue
        scale = (end - start) / sum(durations)
        for step, duration in enumerate(durations):
            origins[visit + step, source + step] = start, scale
            played.setdefault(visit + step, set()).add(source + step)
            start += duration * scale
    return origins, played


def same_occurrence(played, visit, source, final_source):
    return all(played.get(visit + step) == {source + step} for step in range(final_source - source + 1))


def score_boundary(loc, visit, timeline, origins, by_id):
    bar = loc["bar"]
    note_id = loc.get("note_id")
    if note_id:
        exact = by_id.get(f"visit-{visit}-source-{bar}|{loc.get('part_id')}|{note_id}")
        if exact is not None:
            return exact
    origin = origins.get((visit, bar))
    offset = time_at(timeline[bar], loc["q"])
    return origin[0] + offset * origin[1] if origin is not None and offset is not None else None


def video_boundary(target, ordered, points):
    index = bisect_left(ordered, target)
    if index < len(ordered) and abs(ordered[index] - target) < EPSILON:
        return points[ordered[index]][0]
    if index and abs(ordered[index - 1] - target) < EPSILON:
        return points[ordered[index - 1]][0]
    if not 0 < index < len(ordered):
        return None
    first, last = ordered[index - 1], ordered[index]
    first_video = points[first][0]
    last_video, gap = points[last]
    if gap or last_video <= first_video:
        return None
    return first_video + (target - first) * (last_video - first_video) / (last - first)


def valid_location(loc, timeline):
    return (isinstance(loc, dict) and type(loc.get("bar")) is int and 0 <= loc["bar"] < len(timeline)
            and type(loc.get("q")) in (int, float)
            and 0 <= loc["q"] <= timeline[loc["bar"]]["quarters"] + 1e-7)


def valid_span(span, timeline):
    if not isinstance(span, dict) or not valid_location(span.get("start"), timeline):
        return False
    if "end" not in span:
        return True
    start, end = span["start"], span["end"]
    return valid_location(end, timeline) and (start["bar"], start["q"]) < (end["bar"], end["q"])


def preceding_bars(evidence):
    bar = evidence["bar"]
    # A downbeat needs the previous measure for a lead-in. A later attack has its own.
    candidates = (bar - 1, bar) if evidence["q"] <= EPSILON else (bar, bar - 1)
    for index in candidates:
        if index >= 0:
            yield {"loc": {"bar": index, "q": 0}, "kind": "bar"}


def nearby_openings(span, context_for_span):
    # Only a lyric line or slur establishes that a more distant opening
    # belongs to the attack. Apply this to measured and interpolated times.
    start = span["start"]
    for item in context_for_span(span) if context_for_span else ():
        if item["kind"] == "section" and start["bar"] - item["loc"]["bar"] > 1:
            continue
        yield item
    yield from preceding_bars(start)


def map_clip(timetable, timeline, spans, context_for_span=None):
    points = timetable_points(timetable)
    ordered = sorted(points)
    by_id = {item.get("targetId"): number(item.get("scoreSeconds"), None) for item in timetable.get("points") or []
             if isinstance(item.get("targetId"), str)}
    origins, played = bar_origins(timetable, timeline, points)

    def with_context(span, visit, start, first, last=None):
        # Continuous playback needs a connected path from the phrase to the attack only.
        start_loc = span["start"]
        start_bar = start_loc["bar"]
        label = timeline[start_bar]["label"]
        clip = {"start": round(first, 3), "end": round(last, 3) if last is not None else None,
                "bar_label": label, "playback_start": round(first, 3), "playback_bar_label": label,
                "playback_kind": "evidence"}
        for context in nearby_openings(span, context_for_span):
            loc = context["loc"]
            bar = loc["bar"]
            if not 0 <= bar <= start_bar:
                continue
            context_visit = visit - (start_bar - bar)
            if not same_occurrence(played, context_visit, bar, start_bar):
                continue
            boundary = score_boundary(loc, context_visit, timeline, origins, by_id)
            if boundary is None or boundary > start + EPSILON:
                continue
            target = video_boundary(boundary, ordered, points)
            if target is None or target > first + EPSILON or not continuous_between(boundary, start, ordered, points):
                continue
            clip.update(playback_start=round(target, 3), playback_bar_label=timeline[bar]["label"],
                        playback_kind=context["kind"])
            if context.get("label"):
                clip["playback_label"] = context["label"]
            break
        return clip

    start_only = None
    for span in spans:
        if not valid_span(span, timeline):
            continue
        start_loc, end_loc = span["start"], span.get("end")
        start_bar = start_loc["bar"]
        end_bar = end_loc["bar"] if end_loc is not None else start_bar
        for visit in sorted(visit for visit, sources in played.items() if sources == {start_bar}):
            start = score_boundary(start_loc, visit, timeline, origins, by_id)
            if start is None:
                continue
            first = video_boundary(start, ordered, points)
            if first is None:
                continue
            if end_loc is None:
                label = timeline[start_bar]["label"]
                return {"start": round(first, 3), "end": None, "bar_label": label,
                        "playback_start": round(first, 3), "playback_bar_label": label,
                        "playback_kind": "section"}
            # Keep a usable start while looking for a fully mapped repeat or alternative.
            if start_only is None:
                start_only = (span, visit, start, first)
            if not same_occurrence(played, visit, start_bar, end_bar):
                continue
            end = score_boundary(end_loc, visit + end_bar - start_bar, timeline, origins, by_id)
            if end is None or end <= start:
                continue
            if not continuous_between(start, end, ordered, points):
                continue
            last = video_boundary(end, ordered, points)
            if last is not None and last > first:
                return with_context(span, visit, start, first, last)
    return with_context(*start_only) if start_only else None


@dataclass(frozen=True)
class Gap:
    before: int
    after: int
    video_start: float
    video_end: float
    score_duration: float


def gap_bounds(timetable, timeline, bar):
    """Only consider a unique, forward gap in one traversal of the score."""
    anchors = []
    for item in timetable.get("points") or []:
        score = number(item.get("scoreSeconds"), -1)
        video = number(item.get("videoSeconds"), -1)
        if score < 0 or video < 0:
            continue
        target = VISIT.fullmatch(str(item.get("targetId") or ""))
        if target and int(target[2]) == bar:
            return None
        anchors.append((score, video, target, item))
    anchors.sort(key=lambda point: point[0])
    candidate = None
    for first, last in zip(anchors, anchors[1:]):
        start, first_video, left, before = first
        end, last_video, right, after = last
        if not (after.get("breakBefore") and left and right and start < end and first_video < last_video):
            continue
        lo, hi = int(left[2]), int(right[2])
        if not lo < bar < hi < len(timeline) or int(right[1]) - int(left[1]) != hi - lo:
            continue
        if candidate or before.get("pass") != after.get("pass"):
            return None
        candidate = Gap(lo, hi, first_video, last_video, end-start)
    return candidate


def playback_clip(raw, timetable, timeline, spans, context_for_span=None):
    """Prefer a directly mapped occurrence when several locations match."""
    direct = map_clip(raw, timeline, spans, context_for_span)
    if direct and (direct["end"] is not None or direct["playback_kind"] == "section"):
        return direct
    connected = map_clip(timetable, timeline, spans, context_for_span)
    if direct and (not connected or direct["start"] != connected["start"]):
        return direct
    if connected and not direct:
        for span in spans:
            if not valid_span(span, timeline):
                continue
            bar = span["start"]["bar"]
            if timeline[bar]["label"] != connected["bar_label"]:
                continue
            gap = gap_bounds(raw, timeline, bar)
            if gap:
                connected["estimate"] = {
                    "from_bar": timeline[gap.before]["label"], "to_bar": timeline[gap.after]["label"],
                    "from_seconds": gap.video_start, "to_seconds": gap.video_end,
                    "score_seconds": round(gap.score_duration, 3),
                }
            break
    return connected


def unmapped_clip_status(timetable, timeline, spans):
    span = next((span for span in spans if valid_span(span, timeline)), None)
    if span is None:
        return None
    bar = span["start"]["bar"]
    status = {"reason": "unmapped", "bar_label": timeline[bar]["label"]}
    bounds = gap_bounds(timetable, timeline, bar)
    if bounds:
        return {"reason": "timetable_gap", "bar_label": status["bar_label"],
                "before_bar_label": timeline[bounds.before]["label"], "after_bar_label": timeline[bounds.after]["label"]}
    return status


def map_events(timetable, timeline, notes, *, drums=False, syllables=None):
    """Map each occurrence independently. Never join a tie across a cut or a repeat."""
    points = timetable_points(timetable)
    ordered = sorted(points)
    origins, played = bar_origins(timetable, timeline, points)
    by_id = {item["targetId"]: number(item.get("scoreSeconds"), None)
             for item in timetable.get("points") or [] if isinstance(item.get("targetId"), str)}
    visits = defaultdict(list)
    for visit, sources in played.items():
        if len(sources) == 1:
            visits[next(iter(sources))].append(visit)
    track = []
    for note in notes:
        bar, last_bar = note.start["bar"], note.end["bar"]
        for visit in visits[bar]:
            if not same_occurrence(played, visit, bar, last_bar):
                continue
            start = score_boundary(note.start, visit, timeline, origins, by_id)
            end = score_boundary(note.end, visit + last_bar - bar, timeline, origins, by_id)
            if start is None or end is None or end <= start or not continuous_between(start, end, ordered, points):
                continue
            onset = video_boundary(start, ordered, points)
            release = video_boundary(end, ordered, points)
            if onset is not None and release is not None and release > onset:
                event = [round(onset, 3), round(release, 3),
                         note.voices if drums else note.pitch, timeline[bar]["label"]]
                if syllables:
                    text = syllables.get((bar, round(note.start["q"], 6)))
                    if text:
                        event.append(text)
                track.append(event)
    return sorted(track, key=lambda e: e[0])


def map_vocal_track(timetable, timeline, notes):
    return map_events(timetable, timeline, notes)


def load_playback_parts(database, song_id, score_id, model_sha, base_url):
    with database.connection() as conn:
        parts = [dict(p) for p in conn.execute("""SELECT part_id, instrument, name, tab_staves
            FROM score_parts WHERE song_id=? AND score_id=? ORDER BY name, part_id""", (song_id, score_id))]
    # Existing indexes predate staff metadata. Read it once per edition without
    # rebuilding analysis, changing raw notes or re-embedding the score.
    missing = [p for p in parts if p["instrument"] in ("guitar", "bass") and p["tab_staves"] is None]
    if not missing:
        return parts
    try:
        model = _read_score_model(base_url, song_id, score_id, model_sha)
        staves = {p["id"]: tablature_staves(p) for p in model.get("partList") or []}
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, EOFError):
        return parts
    with database.connection() as conn:
        for part in missing:
            if part["part_id"] not in staves:
                continue
            part["tab_staves"] = json.dumps(staves[part["part_id"]])
            conn.execute("""UPDATE score_parts SET tab_staves=?
                WHERE song_id=? AND score_id=? AND part_id=? AND tab_staves IS NULL
                AND EXISTS (SELECT 1 FROM score_models m WHERE m.song_id=score_parts.song_id
                            AND m.score_id=score_parts.score_id AND m.model_sha=?)""",
                         (part["tab_staves"], song_id, score_id, part["part_id"], model_sha))
    return parts


def performance_data(database, song_id, score_id, row, timetable, timeline, preferred, base_url):
    """Return all playable parts on one recording clock. Changing parts needs no player reload."""
    from drum_passages import timed_onsets
    from score_retrieval import load_part
    from vocal_passages import load_vocal_notes, timed_notes
    from score_syllables import syllable_map, lyric_lead

    if not timeline or any((b.get("seconds") or 0) <= 0 for b in timeline):
        return None
    parts = load_playback_parts(database, song_id, score_id, row["model_sha"], base_url)
    song = {"id": song_id, "title": song_id}
    streams = unpack(row["score_lyrics"])
    lyrics = json.loads(row["lyrics"])
    names = {**PART_LABELS, "vocal": "보컬", "violin": "바이올린", "viola": "비올라",
             "cello": "첼로", "strings": "현악", "brass": "금관", "clarinet": "클라리넷",
             "contrabass": "콘트라베이스"}
    lead_id = None
    if not any(p["instrument"] in ("vocals", "vocal") for p in parts):
        lead_id, _ = lyric_lead(streams, lyrics)
    labels = ["가사 선율" if p["part_id"] == lead_id else names.get(p["instrument"], p["name"]) for p in parts]
    totals, seen = Counter(labels), Counter()
    tracks = []
    for info, label in zip(parts, labels):
        part_id, instrument = info["part_id"], info["instrument"]
        extra = {}
        seen[label] += 1
        if totals[label] > 1:
            label = f"{label} {seen[label]}"
        try:
            if instrument in ("vocals", "vocal"):
                loaded = load_vocal_notes(database, song, score_id, part_id)
                if not loaded:
                    continue
                syllables = syllable_map(streams, part_id, lyrics)
                events = map_events(timetable, timeline, loaded[2], syllables=syllables)
            else:
                part = load_part(database, song, instrument, score_id=score_id, part_id=part_id)
                if len(part.rows) != len(timeline):
                    continue
                if instrument == "drums":
                    hits, offsets = timed_onsets(part.rows, timeline)
                    events = map_events(timetable, timeline, hits, drums=True)
                    # Preserve the original tempo for independent score playback.
                    # Exact quarter offsets also retain tuplets and simultaneous hits.
                    if offsets and hits:
                        elapsed = 0
                        extra["measures"] = []
                        for i, bar in enumerate(timeline):
                            extra["measures"].append({
                                "label": bar["label"], "quarters": bar["quarters"], "beat": bar.get("beat_quarters", 1),
                                "time": round(elapsed, 6), "duration": round(bar["seconds"], 6),
                                "hits": [[round(hit.start["q"], 6), hit.voices, round(hit.seconds, 6)]
                                         for hit in hits[offsets[i]:offsets[i+1]]],
                            })
                            elapsed += bar["seconds"]
                else:
                    notes = timed_notes(part.rows, timeline)
                    if instrument in ("guitar", "bass"):
                        # Legacy two-staff scores put standard notation first.
                        # Use that convention only if the original is unavailable.
                        if info["tab_staves"] is None:
                            excluded = {"2"} if any(str(n.lane[0]) == "1" for n in notes) else set()
                        else:
                            excluded = set(map(str, json.loads(info["tab_staves"])))
                        notes = [n for n in notes if str(n.lane[0]) not in excluded]
                    if part_id == lead_id:
                        events = map_events(timetable, timeline, notes, syllables=syllable_map(streams, part_id, lyrics))
                    else:
                        events = map_events(timetable, timeline, notes)
                    # Unisons on the same staff occupy a single rectangle.
                    events = list(dict.fromkeys(map(tuple, events)))
        except ValueError:
            continue
        if events or extra.get("measures"):
            tracks.append({"id": part_id, "label": label, "name": info["name"], "instrument": instrument,
                           "events": events, **extra})
    if not tracks:
        return None
    # A marker or chord can be attached to an arbitrary staff. Only explicit
    # part evidence overrides the default sung melody.
    if not any(t["id"] == preferred for t in tracks):
        voices = [t for t in tracks if t["instrument"] in ("vocals", "vocal") or t["id"] == lead_id]
        lead = max(voices, key=lambda t: sum(len(e) > 4 for e in t["events"]), default=tracks[0])
        preferred = lead["id"]
    points = timetable_points(timetable)
    ordered = sorted(points)
    origins, _ = bar_origins(timetable, timeline, points)
    bars = []
    for (_, bar), (start, scale) in origins.items():
        end = start + timeline[bar]["seconds"] * scale
        first, last = video_boundary(start, ordered, points), video_boundary(end, ordered, points)
        if first is not None and last is not None and last > first and continuous_between(start, end, ordered, points):
            bars.append([round(first, 3), round(last, 3), timeline[bar]["label"]])
    return {"selected": preferred, "parts": tracks, "bars": sorted(bars)}


def load_score_clip(database, source, song_id, request, *, tracks=False):
    full_song = request is None and tracks
    if full_song:
        with database.connection() as conn:
            edition = conn.execute("""SELECT score_id FROM score_parts WHERE song_id=?
                GROUP BY score_id ORDER BY max(instrument IN ('vocals','vocal')) DESC,
                count(*) DESC, score_id LIMIT 1""", (song_id,)).fetchone()
        if not edition:
            return {"video_id": None, "clip": None}
        request = {"score_id": edition["score_id"], "spans": []}
    score_id, spans = request.get("score_id"), request.get("spans")
    if not full_song and (not isinstance(score_id, str) or not isinstance(spans, list) or not 1 <= len(spans) <= 8):
        raise ValueError("악보 위치를 확인해 주세요.")
    with database.connection() as connection:
        row = connection.execute("""SELECT m.model_id, m.model_sha, a.timeline, a.lyrics AS score_lyrics, s.lyrics
            FROM score_models AS m
            JOIN score_analyses AS a USING (song_id, score_id)
            JOIN song_documents AS s ON s.id = m.song_id
            WHERE m.song_id = ? AND m.score_id = ? AND a.version = ?""", (song_id, score_id, ANALYSIS_VERSION)).fetchone()
    if row is None:
        return {"video_id": None, "clip": None}
    video = source.fetch_score_video(song_id, score_id)
    if video is None:
        return {"video_id": None, "clip": None}
    video_id = video.get("videoId")
    timetable = video.get("timetable") or {}
    identity = timetable.get("identity") or {}
    # Some published timetables use the score model ID as the score ID.
    linked = (identity.get("modelId") == row["model_id"]
              and identity.get("scoreId") in (score_id, row["model_id"])
              and identity.get("sourceModelSha256") == row["model_sha"]
              and (identity.get("recording") or {}).get("id") == video_id)
    def contexts(span):
        yield from lyric_openings(unpack(row["score_lyrics"]), json.loads(row["lyrics"]), span)
        yield from notated_openings(source.base_url, song_id, score_id, row["model_sha"], span)

    if not linked:
        return {"video_id": video_id, "clip": None}
    timeline = unpack(row["timeline"])
    raw = timetable
    timetable = playback_timetable(raw)
    clip = None if full_song else playback_clip(raw, timetable, timeline, spans, contexts)
    result = {"video_id": video_id, "clip": clip}
    part_id = request.get("vocal_part")
    if tracks:
        preferred = request.get("preferred_part") or part_id
        result["performance"] = performance_data(database, song_id, score_id, row, timetable, timeline,
                                                 preferred, source.base_url)
    elif (clip and isinstance(part_id, str) and part_id and len(spans) == 1
            and spans[0]["start"].get("part_id") == part_id):
        from vocal_passages import load_vocal_notes
        loaded = load_vocal_notes(database, {"id": song_id, "title": song_id}, score_id, part_id)
        if loaded:
            result["vocal_track"] = map_vocal_track(timetable, timeline, loaded[2])
    if clip is None:
        status = unmapped_clip_status(raw, timeline, spans)
        if status:
            result["clip_status"] = status
            if result.get("performance"):
                result["performance"]["requested_bar"] = status["bar_label"]
    return result
