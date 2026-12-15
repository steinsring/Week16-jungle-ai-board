import json
import math
import sqlite3
import zlib
from concurrent.futures import ThreadPoolExecutor

from score_analysis import ANALYSIS_VERSION, analyze_model
from score_notation import MeasureClock, PITCH_CLASSES, bar_label, number, part_metadata, tablature_staves


FEATURE_VERSION = 2
SLOTS = 48
CHORD_KINDS = (
    "major", "minor", "augmented", "diminished", "dominant", "major-seventh",
    "minor-seventh", "diminished-seventh", "augmented-seventh", "half-diminished",
    "major-minor", "major-sixth", "minor-sixth", "dominant-ninth", "major-ninth",
    "minor-ninth", "dominant-11th", "major-11th", "minor-11th", "dominant-13th",
    "major-13th", "minor-13th", "suspended-second", "suspended-fourth", "Neapolitan",
    "Italian", "French", "German", "pedal", "power", "Tristan", "none", "other",
)
CHORD_CHANNEL = {kind.casefold(): 24 + i for i, kind in enumerate(CHORD_KINDS)}
HARMONY_CHANNELS = 24 + len(CHORD_KINDS)
RHYTHM_CHANNELS = 2
PITCH_CHANNELS = 24
PERCUSSION_CHANNELS = 129
TIMING_FIELDS = {
    "id", "type", "offset", "duration", "staff", "voice", "pitch", "root", "bass",
    "kind", "kindText", "degrees", "instrumentId", "midiUnpitched", "unpitched",
    "tie", "grace", "isGrace", "isRest", "isCue", "noteType", "timeModification",
}


def pitch_class(pitch):
    if not isinstance(pitch, dict) or pitch.get("step") not in PITCH_CLASSES:
        return None
    semitones = PITCH_CLASSES[pitch["step"]] + number(pitch.get("alter"))
    return math.floor(semitones + 0.5) % 12


def slot_span(offset, duration, bar_duration):
    start = max(0, math.floor(offset * SLOTS / bar_duration))
    stop = min(SLOTS, math.ceil((offset + duration) * SLOTS / bar_duration))
    return range(start, stop)


def percussion_channel(event, part, legacy_musicxml):
    midi = event.get("midiUnpitched")
    instrument_id = event.get("instrumentId")
    mapping = part.get("midiInstrumentMap") or {}
    mapped = mapping.get(instrument_id)
    encoding = part.get("midiUnpitchedEncoding")
    if encoding == "gm-zero-based-v1" and type(mapped) is int and 0 <= mapped < 128:
        midi = mapped
    elif (legacy_musicxml and encoding is None and event.get("unpitched") and type(mapped) is int
          and mapped == midi and 1 <= mapped <= 128):
        midi = mapped - 1
    if midi is None:
        midi = mapped
    return midi if type(midi) is int and 0 <= midi < 128 else 128


def vectors_for_notes(events, part, bar_duration, legacy_musicxml):
    rhythm = bytearray(SLOTS * RHYTHM_CHANNELS)
    pitch = percussion = None
    for event in events:
        if event["type"] != "note" or event.get("isRest") or event.get("isCue"):
            continue
        offset = number(event.get("offset"))
        duration = number(event.get("duration"))
        if event.get("isGrace") or event.get("grace") or offset < 0 or offset >= bar_duration or duration <= 0:
            continue
        onset = not (event.get("tie") or {}).get("stop")
        span = slot_span(offset, duration, bar_duration)
        if onset:
            index = span.start * RHYTHM_CHANNELS
            rhythm[index] = min(255, rhythm[index] + 1)
        for slot in span:
            index = slot * RHYTHM_CHANNELS + 1
            rhythm[index] = min(255, rhythm[index] + 1)

        if event.get("unpitched") or event.get("midiUnpitched") is not None or part.get("instrument") == "drums":
            if onset:
                if percussion is None:
                    percussion = bytearray(SLOTS * PERCUSSION_CHANNELS)
                channel = percussion_channel(event, part, legacy_musicxml)
                percussion[span.start * PERCUSSION_CHANNELS + channel] = 1
            continue

        channel = pitch_class(event.get("pitch"))
        if channel is not None:
            if pitch is None:
                pitch = bytearray(SLOTS * PITCH_CHANNELS)
            if onset:
                pitch[span.start * PITCH_CHANNELS + channel] = 1
            for slot in span:
                pitch[slot * PITCH_CHANNELS + 12 + channel] = 1
    return rhythm, pitch, percussion


def vector_for_chords(events, carried, bar_duration):
    changes = {}
    for event in events:
        if event["type"] != "chord":
            continue
        offset = number(event.get("offset"))
        if 0 <= offset <= bar_duration:
            changes.setdefault(offset, []).append(event)
    if carried and 0 not in changes:
        changes[0] = carried
    if not changes:
        return None, None

    harmony = bytearray(SLOTS * HARMONY_CHANNELS)
    offsets = sorted(changes)
    for i, offset in enumerate(offsets):
        end = offsets[i + 1] if i + 1 < len(offsets) else bar_duration
        for chord in changes[offset]:
            kind = str(chord.get("kind", "other")).casefold()
            channels = [CHORD_CHANNEL.get(kind, CHORD_CHANNEL["other"])]
            root = pitch_class(chord.get("root"))
            if kind != "none" and root is not None:
                bass = pitch_class(chord.get("bass"))
                channels.extend((root, 12 + (root if bass is None else bass)))
            for slot in slot_span(offset, end - offset, bar_duration):
                for channel in channels:
                    harmony[slot * HARMONY_CHANNELS + channel] = 1
    return harmony if any(harmony) else None, changes[offsets[-1]]


def compress_vector(vector):
    return zlib.compress(vector, 1) if vector is not None else None


def encode_bars(model, reference):
    if not isinstance(model, dict) or not isinstance(model.get("parts"), list):
        raise ValueError("악보 모델에 파트 목록이 없어요.")
    metadata = part_metadata(model, reference)
    edition_key = (reference["song_id"], reference["score_id"])
    legacy_musicxml = (model.get("meta") or {}).get("source") == "musicxml"
    part_rows = []
    bar_rows = []
    for part in model["parts"]:
        part_id = part["id"]
        info = metadata.get(part_id, {})
        part_rows.append((*edition_key, part_id, info.get("name") or part.get("name") or "",
                          info.get("instrument") or part.get("instrument") or "", json.dumps(tablature_staves(info))))
        clock = MeasureClock()
        clock.apply(model.get("defaults") or {})
        carried = None
        for bar_index, measure in enumerate(part["measures"]):
            clock.apply(measure.get("attributes") or {})
            events = [event for event in measure.get("events") or [] if event.get("type") in {"note", "chord"}]
            duration = clock.duration(measure, events)
            harmony, carried = vector_for_chords(events, carried, duration)
            rhythm, pitch, percussion = vectors_for_notes(events, info, duration, legacy_musicxml)
            event_timing = [{key: value for key, value in event.items() if key in TIMING_FIELDS} for event in events]
            bar_rows.append((
                *edition_key, part_id, bar_index, str(measure.get("id") or ""), bar_label(measure, bar_index),
                clock.divisions, clock.beats, clock.beat_type, duration,
                compress_vector(harmony), compress_vector(rhythm), compress_vector(pitch),
                compress_vector(percussion), zlib.compress(json.dumps(event_timing, separators=(",", ":")).encode(), 1),
            ))
    if not bar_rows:
        raise ValueError("악보 모델에 벡터화할 마디가 없어요.")
    return part_rows, bar_rows


def current_models(database):
    with database.connection() as connection:
        return {
            (row["song_id"], row["score_id"]): (row["model_sha"], row["feature_version"], row["version"])
            for row in connection.execute("""SELECT m.song_id, m.score_id, m.model_sha, m.feature_version, a.version
                FROM score_models AS m LEFT JOIN score_analyses AS a USING (song_id, score_id)""")
        }


def store_model(database, reference, vectors, analysis):
    song_id, score_id = reference["song_id"], reference["score_id"]
    with database.connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT model_sha, feature_version FROM score_models WHERE song_id = ? AND score_id = ?",
            (song_id, score_id),
        ).fetchone()
        changed = not existing or tuple(existing) != (reference["model_sha"], FEATURE_VERSION)
        if changed:
            if vectors is None:
                raise sqlite3.IntegrityError("기존 악보 판본이 변경됐어요. 악보 색인을 다시 실행해 주세요.")
            parts, bars = vectors
            connection.execute("DELETE FROM score_models WHERE song_id = ? AND score_id = ?", (song_id, score_id))
            connection.execute(
                """INSERT INTO score_models (song_id, score_id, model_id, model_sha, title, feature_version)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (song_id, score_id, reference["model_id"], reference["model_sha"], reference["title"], FEATURE_VERSION),
            )
            connection.executemany(
                "INSERT INTO score_parts (song_id, score_id, part_id, name, instrument, tab_staves) "
                "VALUES (?, ?, ?, ?, ?, ?)", parts,
            )
            connection.executemany(
                """INSERT INTO score_bars (song_id, score_id, part_id, bar_index, bar_id, bar_label,
                divisions, meter_beats, meter_beat_type, duration, harmony_vector, rhythm_vector,
                pitch_vector, percussion_vector, event_timing)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", bars,
            )
        connection.execute(
            """INSERT INTO score_analyses (song_id, score_id, version, metrics, timeline, lyrics)
            VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (song_id, score_id) DO UPDATE SET
                version = excluded.version, metrics = excluded.metrics,
                timeline = excluded.timeline, lyrics = excluded.lyrics""",
            (song_id, score_id, ANALYSIS_VERSION, *analysis),
        )
    return len(bars) if changed else 0


def index_scores(database, source, references, report):
    indexed = current_models(database)
    total_bars = 0
    imported = 0
    analyzed = 0
    failed = 0
    pending = [ref for ref in references if indexed.get((ref["song_id"], ref["score_id"]))
               != (ref["model_sha"], FEATURE_VERSION, ANALYSIS_VERSION)]

    def prepare(ref):
        try:
            model = source.fetch_score_model(ref)
            previous = indexed.get((ref["song_id"], ref["score_id"])) or ()
            vectors = encode_bars(model, ref) if previous[:2] != (ref["model_sha"], FEATURE_VERSION) else None
            return (vectors, analyze_model(model, ref)), None
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, EOFError) as error:
            return None, str(error)

    workers = 4
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(pending), workers):
            batch = pending[start:start + workers]
            for ref, (result, error) in zip(batch, pool.map(prepare, batch)):
                if error is not None:
                    report(f"판본 {ref['score_id']} 실패 ({error})")
                    failed += 1
                    continue
                vectors, analysis = result
                try:
                    saved = store_model(database, ref, vectors, analysis)
                except sqlite3.IntegrityError as write_error:
                    report(f"판본 {ref['score_id']} 저장 실패 ({write_error})")
                    failed += 1
                    continue
                analyzed += 1
                if saved:
                    imported += 1
                    total_bars += saved
    return imported, analyzed, len(references) - failed - analyzed, failed, total_bars
