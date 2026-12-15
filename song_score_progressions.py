import json
import zlib
from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import groupby

from score_analysis import note_position
from score_notation import PITCH_CLASSES, number, midi_pitch


MAJOR_SCALE = (0, 2, 4, 5, 7, 9, 11)


@dataclass(frozen=True)
class ChordRoot:
    pitch_class: int
    name: str
    bar: int
    label: str
    quarter: float
    beat_type: float
    family: str
    symbol: str
    voicing: tuple
    position: float
    bar_quarters: float

    def location(self):
        beat = self.quarter * self.beat_type / 4 + 1
        return f"{self.label}마디 {beat:.2f}".rstrip("0").rstrip(".") + "박"


def root_interval_pattern(pitches):
    return tuple((pitch - pitches[0]) % 12 for pitch in pitches)


def degree_pattern(degrees):
    if not isinstance(degrees, (list, tuple)) or not 2 <= len(degrees) <= 32 or any(
        type(degree) is not int or not 1 <= degree <= 7 for degree in degrees
    ):
        raise ValueError("코드 진행은 1~7 사이의 정수 음도를 2~32개 입력해 주세요.")
    return root_interval_pattern(tuple(MAJOR_SCALE[degree - 1] for degree in degrees))


def written_root(event):
    kind = str(event.get("kind") or "").strip().casefold()
    label = "".join(char for char in str(event.get("kindText") or "").casefold() if char.isalpha())
    root = event.get("root")
    if kind == "none" or label in {"nc", "nochord"} or not isinstance(root, dict):
        return None
    step = root.get("step")
    alter = number(root.get("alter", 0), None)
    if not isinstance(step, str) or step not in PITCH_CLASSES or alter is None or alter % 1:
        return None
    alter = int(alter)
    mark = "♯" if alter > 0 else "♭"
    name = step + mark * abs(alter) if abs(alter) <= 3 else f"{step}({alter:+d})"
    return (PITCH_CLASSES[step] + alter) % 12, name


SUFFIX = {
    "major": "", "minor": "m", "dominant": "7", "major-seventh": "maj7", "minor-seventh": "m7",
    "suspended-second": "sus2", "suspended-fourth": "sus4", "major-sixth": "6", "minor-sixth": "m6",
    "diminished": "dim", "diminished-seventh": "dim7", "half-diminished": "m7♭5", "augmented": "aug",
    "minor-ninth": "m9", "major-ninth": "maj9", "dominant-ninth": "9", "dominant-13th": "13",
    "minor-11th": "m11", "major-minor": "mMaj7", "power": "5",
}


def harmony(event, name, pitch_class):
    kind = str(event.get("kind") or "").strip().casefold()
    family = kind.split("-")[0]
    if kind == "major-minor":
        family = "minor"
    elif family == "dominant":
        family = "major"
    elif family == "suspended":
        family = kind
    elif kind == "half-diminished":
        family = "diminished"
    if kind not in SUFFIX:
        return "", "", ()
    suffix = str(event.get("kindText") or SUFFIX[kind]).strip()
    bass = written_root({"root": event.get("bass")})
    symbol = name + suffix + ("/" + bass[1] if bass and bass[1] != name else "")
    return family, symbol, (kind, suffix.replace("maj7", "M7"), (bass[0] - pitch_class) % 12 if bass else 0)


def part_roots(bars):
    previous_bar = None
    elapsed = 0
    for bar in bars:
        index = bar["bar_index"]
        if previous_bar is not None and index != previous_bar + 1:
            yield None
        previous_bar = index
        origin = elapsed
        if bar["divisions"] > 0:
            elapsed += bar["duration"] / bar["divisions"]
        if "inferred" in bar.keys():
            yield from bar["inferred"] or [None]
            continue
        chords = [event for event in json.loads(zlib.decompress(bar["event_timing"])) if event.get("type") == "chord"]
        if not chords:
            if not bar["has_harmony"]:
                yield None
            continue
        offsets = [number(event.get("offset"), -1) for event in chords]
        if bar["divisions"] <= 0 or any(not 0 <= offset < bar["duration"] for offset in offsets):
            yield None
            continue
        events_at_time = sorted(zip(offsets, chords), key=lambda item: item[0])
        for offset, events in groupby(events_at_time, key=lambda item: item[0]):
            events = [e for _, e in events]
            roots = [written_root(event) for event in events]
            if None in roots or len({root[0] for root in roots}) != 1:
                yield None
                continue
            pitch_class, name = roots[0]
            qualities = {harmony(event, name, pitch_class) for event in events}
            family, symbol, voicing = qualities.pop() if len(qualities) == 1 else ("", "", ())
            quarter = offset / bar["divisions"]
            yield ChordRoot(pitch_class, name, index, bar["bar_label"], quarter, bar["meter_beat_type"],
                            family, symbol, voicing, origin + quarter, bar["duration"] / bar["divisions"])


def scan_progression(bars, pattern):
    coverage = set()
    matches = {}
    for (song_id, score_id, part_id, name), part in groupby(
        bars, key=lambda row: (row["song_id"], row["score_id"], row["part_id"], row["name"]),
    ):
        window = deque(maxlen=len(pattern))
        for chord in part_roots(part):
            if chord is None:
                window.clear()
                continue
            coverage.add((song_id, score_id))
            window.append(chord)
            if len(window) != len(pattern):
                continue
            if root_interval_pattern(tuple(note.pitch_class for note in window)) == pattern:
                key = score_id, window[0].bar, window[0].quarter, part_id
                current = matches.get(song_id)
                if current is None or key < current[0]:
                    matches[song_id] = key, name, tuple(window)
                break
    return coverage, matches


def progression_answer(answer, sources=(), songs=()):
    return {"answer": answer, "sources": list(sources), "song_scores": list(songs), "mode": "score_progression",
            "insufficient": not sources}


def coded_bars(connection, by_id):
    names = ", ".join("?" for _ in by_id)
    return connection.execute(
            f"""WITH coded_parts AS (
                SELECT DISTINCT song_id, score_id, part_id FROM score_bars
                WHERE song_id IN ({names}) AND harmony_vector IS NOT NULL
            )
            SELECT b.song_id, b.score_id, b.part_id, p.name, b.bar_index, b.bar_label,
                   b.divisions, b.meter_beat_type, b.duration, b.event_timing,
                   b.harmony_vector IS NOT NULL AS has_harmony
            FROM coded_parts JOIN score_bars AS b USING (song_id, score_id, part_id)
            JOIN score_parts AS p USING (song_id, score_id, part_id)
            ORDER BY b.song_id, b.score_id, b.part_id, b.bar_index""",
            tuple(by_id),
        )


def find_score_progression(database, songs, degrees):
    pattern = degree_pattern(degrees)
    by_id = {song["id"]: song for song in songs}
    if not by_id:
        return progression_answer("선택 범위에서 공개 악보를 조회할 곡을 찾지 못했어요.")
    with database.connection() as connection:
        coverage, matches = scan_progression(coded_bars(connection, by_id), pattern)
    if not coverage:
        return progression_answer("선택 범위의 공개 악보에서 코드 근음 표기를 확인하지 못했어요.")

    checked_songs = len({song_id for song_id, _ in coverage})
    query = " → ".join(str(degree) for degree in degrees)
    scope = (f"코드 근음을 확인할 수 있는 **{checked_songs}곡 · {len(coverage)}개 판본**에서 "
             f"장음계 음도 **{query}**의 근음 간격을 비교했어요.")
    if not matches:
        return progression_answer(f"{scope} 연속으로 일치하는 근음 구간을 찾지 못했어요.")

    matched = [by_id[song_id] for song_id in by_id if song_id in matches]
    first_song = matched[0]
    (score_id, _, _, part_id), part_name, notes = matches[first_song["id"]]
    start, end = notes[0], notes[-1]
    note_names = " → ".join(note.name for note in notes)
    # Degree search intentionally matches roots, but the player needs the
    # written qualities and bass notes to reconstruct the passage by ear.
    symbols = " → ".join(note.symbol for note in notes) if all(note.symbol for note in notes) else ""
    written = f"악보 코드는 **{symbols}**예요. " if symbols else ""
    location = f"{start.location()}–{end.location()}"
    answer = (f"〈{first_song['title']}〉 **{location}**의 {written}근음은 **{note_names}** 순서예요. [1]\n\n"
              f"{scope} 총 **{len(matched)}곡**의 근음 간격이 일치해요. 화음 종류와 전위는 달라도 포함하며 실제 조성은 별도 확인이 필요해요.")
    source = {"id": first_song["id"], "title": first_song["title"],
              "label": f"[1] {part_name + ' ' if part_name else ''}악보 코드 · {location} · {symbols or ('근음 ' + note_names)}",
              "clip": {"score_id": score_id, "spans": [{"start": note_position(part_id, start.bar, start.quarter),
                                                       "end": note_position(part_id, end.bar, end.bar_quarters)}]}}
    return progression_answer(answer, [source], matched)


# Compare consecutive written chord changes, preserving their locations in each
# recording. The signature is invariant under a single transposition.
def chord_windows(bars, start_bar=None, length=None, anchor=None):
    for (song, score, part), staff in groupby(bars, key=lambda b: (b["song_id"], b["score_id"], b["part_id"])):
        if anchor:
            if score != anchor["score_id"]:
                continue
            loc = anchor["spans"][0]["start"]
            staff = (b for b in staff if loc["bar"] <= b["bar_index"] < loc["bar"] + length)
        elif start_bar is not None:
            staff = list(staff)
            starts = [b["bar_index"] for b in staff if b["bar_label"] == str(start_bar)]
            if len(starts) != 1:
                continue
            staff = (b for b in staff if starts[0] <= b["bar_index"] < starts[0] + length)
        run = deque(maxlen=8)
        for chord in part_roots(staff):
            if chord is None or not chord.family:
                run.clear()
                continue
            if anchor and chord.bar == loc["bar"] and chord.quarter < loc["q"]:
                continue
            if run and chord.symbol == run[-1].symbol:
                continue
            run.append(chord)
            seq = tuple(run)
            for size in range(4, len(seq) + 1):
                window = seq[-size:]
                roots = tuple(c.pitch_class for c in window)
                if len(set(roots)) < 3:
                    continue
                signature = (root_interval_pattern(roots), tuple(c.family for c in window))
                yield song, signature, (score, part, window)


def change_times(notes):
    # Compare spacing of chord changes independently of tempo and double time.
    duration = notes[-1].position - notes[0].position
    return tuple((c.position - notes[0].position) / duration for c in notes[1:-1])


def progression_matches(reference, others, start_bar=None, length=8, anchor=None):
    index = defaultdict(dict)
    for _, signature, entry in chord_windows(reference, start_bar, length, anchor):
        detail = tuple(c.voicing for c in entry[2])
        index[signature].setdefault((change_times(entry[2]), detail), entry)
    best, coverage = {}, set()
    if not index:
        return None, coverage
    for song, signature, entry in chord_windows(others):
        coverage.add(song)
        if signature not in index:
            continue
        times = change_times(entry[2])
        for (ref_times, detail), original in index[signature].items():
            timing_error = sum(abs(x - y) for x, y in zip(times, ref_times))
            same_details = sum(c.voicing == expected for c, expected in zip(entry[2], detail))
            rank = (len(entry[2]), same_details, -round(timing_error, 6), len(set(signature[0])))
            if song not in best or rank > best[song][0]:
                best[song] = (rank, original, entry)
    return best, coverage


def comparison_source(song, entry, role):
    score, part, notes = entry
    first, last = notes[0], notes[-1]
    where = first.location() + "–" + last.location()
    progression = " → ".join(c.symbol for c in notes)
    clip = {"score_id": score, "spans": [{"start": note_position(part, first.bar, first.quarter),
                                          "end": note_position(part, last.bar, last.bar_quarters)}]}
    return {"id": song["id"], "title": song["title"], "artist": song["artist"],
            "range": f"{first.label}–{last.label}마디" if first.bar != last.bar else f"{first.label}마디",
            "chords": [[n.symbol, n.label, n.quarter / n.bar_quarters] for n in notes],
            "label": f"{role} · {where} · {progression}", "clip": clip}


def infer_triad(notes, start, end):
    """Only accept a complete major/minor triad carrying most of the accompaniment."""
    weights = defaultdict(float)
    bass = defaultdict(float)
    for onset, release, pc, is_bass in notes:
        length = max(0, min(release, end) - max(onset, start))
        if length:
            weights[pc] += length
            if is_bass:
                bass[pc] += length
    choices = []
    for root in list(weights):
        for third, family in ((4, "major"), (3, "minor")):
            tones = (root, (root + third) % 12, (root + 7) % 12)
            if not all(weights.get(t) for t in tones):
                continue
            support = sum(weights[t] for t in tones) / sum(weights.values())
            if support >= .8 and (not bass or bass.get(root, 0) == max(bass.values())):
                choices.append((root, family))
    return choices[0] if len(choices) == 1 else None


def accompaniment_bars(conn, song_id):
    """Use the score clock and actual part IDs. Never bridge an unsupported bar."""
    rows = conn.execute("""SELECT b.*, p.instrument, p.tab_staves FROM score_bars b
        JOIN score_parts p USING(song_id,score_id,part_id)
        WHERE song_id=? AND p.instrument IN ('piano','keyboard','guitar','acoustic-guitar','bass')
        ORDER BY b.score_id, b.bar_index, p.instrument, b.part_id""", (song_id,))
    names = "C C♯ D E♭ E F F♯ G A♭ A B♭ B".split()
    for _, edition in groupby(rows, key=lambda b: b["score_id"]):
        origin = 0
        for index, group in groupby(edition, key=lambda b: b["bar_index"]):
            parts = list(group)
            bar = dict(parts[0])
            duration = bar["duration"] / bar["divisions"]
            notes = []
            for row in parts:
                tab = set(json.loads(row["tab_staves"] or "[]"))
                for event in json.loads(zlib.decompress(row["event_timing"])):
                    if (event.get("type") != "note" or event.get("staff", 1) in tab or
                            any(event.get(k) for k in ("isCue","unpitched","isRest","isGrace","grace"))):
                        continue
                    midi = midi_pitch(event.get("pitch"))
                    if midi is None or midi % 1:
                        continue
                    t = number(event.get("offset")) / row["divisions"]
                    notes.append((t, t + number(event.get("duration")) / row["divisions"],
                                  int(midi) % 12, row["instrument"] == "bass"))
            left = infer_triad(notes, 0, duration / 2)
            right = infer_triad(notes, duration / 2, duration)
            spans = [(0, left), (duration / 2, right)] if left and right else [(0, infer_triad(notes, 0, duration))]
            bar["inferred"] = []
            for offset, triad in spans:
                if triad:
                    root, family = triad
                    symbol = names[root] + ("m" if family == "minor" else "")
                    bar["inferred"].append(ChordRoot(root, names[root], index, bar["bar_label"], offset,
                        bar["meter_beat_type"], family, symbol, (), origin + offset, duration))
            yield bar
            origin += duration


def find_similar_progressions(database, song, catalog, start_bar=None, length=8, anchor=None):
    if not song:
        return progression_answer("기준곡을 한 곡으로 특정할 수 없어요. 곡명과 가수를 함께 알려 주세요.")
    others = {s["id"]: s for s in catalog if s["id"] != song["id"]}
    with database.connection() as connection:
        reference = list(coded_bars(connection, [song["id"]]))
        inferred = not reference
        if inferred:
            reference = accompaniment_bars(connection, song["id"])
        matches, coverage = progression_matches(reference,
                                                coded_bars(connection, others) if others else (),
                                                start_bar, length, anchor)
    if matches is None:
        if inferred:
            return progression_answer(f"〈{song['title']}〉에 코드 기호가 없어 반주 음표를 분석했지만 요청 범위에서 비교할 만큼 연속된 화음을 추정하지 못했어요.")
        scope = f"{start_bar}마디부터 {length}마디 안에서" if start_bar is not None else "악보에서"
        if anchor:
            scope = f"지정한 구간 시작부터 {length}마디 안에서"
        return progression_answer(f"〈{song['title']}〉 {scope} 서로 다른 근음이 3개 이상인 연속 코드 4개를 확인하지 못했어요.")
    if not matches:
        return progression_answer(f"〈{song['title']}〉와 다른 {len(coverage)}곡을 비교했지만 근음 간격과 화음 유형이 "
                                  "4개 이상 연속으로 일치하는 구간을 찾지 못했어요.")
    ranked = sorted(matches, key=lambda key: matches[key][0], reverse=True)
    winner = others[ranked[0]]
    rank, original, matched = matches[winner["id"]]
    # Keep the musical roles independent of which citation is mentioned first.
    pairs = [[comparison_source(song, matches[key][1], "기준곡"),
              comparison_source(others[key], matches[key][2], "추천곡")] for key in ranked]
    if inferred:
        for pair in pairs:
            pair[0]["label"] = "반주에서 추정한 기본 화음 · " + pair[0]["label"]
            pair[0]["inferred"] = True
    sources = list(reversed(pairs[0]))
    count, same = rank[:2]
    shift = (matched[2][0].pitch_class - original[2][0].pitch_class + 6) % 12 - 6
    transposition = "같은 높이에서" if not shift else (
        ("반음" if abs(shift) == 1 else f"반음 {abs(shift)}개") + (" 올리면" if shift > 0 else " 내리면"))
    feature = (f"{count}개 코드의 종류와 베이스 음까지 순서대로 맞아요." if count == same else
               f"{count}개 코드의 근음과 기본 화음 유형이 순서대로 맞아요. 코드 종류와 베이스까지 맞는 건 {same}개예요.")
    if inferred:
        feature = f"{count}개 코드의 근음 간격과 장·단화음 순서가 맞아요. 〈{song['title']}〉에는 코드 기호가 없어 반주 음표로 추정했어요. 세부 화음과 전위는 비교하지 않았어요."
    answer = (f"**{winner['title']} · {winner['artist']}**를 추천해요. 〈{song['title']}〉의 아래 진행을 "
              f"{transposition} {feature} [1][2]\n\n"
              f"- {winner['title']} · {sources[0]['label']} [1]\n- {song['title']} · {sources[1]['label']} [2]")
    facts = {"연속 코드 수": count, "코드 종류와 근음 대비 베이스 간격까지 같은 수": same,
             "기준곡에서 추천곡으로 이동한 반음 수": shift, "두 진행 비교": f"기준곡 〈{song['title']}〉을 {transposition} 추천곡 〈{winner['title']}〉와 " + feature,
             "기본 화음 유형": [c.family for c in original[2]], "비교한 다른 곡 수": len(coverage),
             "일치 곡 수": len(ranked), "비교 범위": "두 악보에서 선택한 구간의 연속 코드"}
    if inferred:
        move = "같은 높이에서" if not shift else f"기준곡을 {transposition}"
        answer = (f"**{winner['artist']} 〈{winner['title']}〉**에서 비슷한 진행을 찾았어요. "
                  f"{move} {count}개 코드의 근음과 장·단화음 순서가 일치해요. [1][2]\n\n"
                  f"- 〈{song['title']}〉 {sources[1]['range']} · 추정 " + " → ".join(c[0] for c in sources[1]["chords"]) + " [2]\n"
                  f"- 〈{winner['title']}〉 {sources[0]['range']} · 악보 " + " → ".join(c[0] for c in sources[0]["chords"]) + " [1]\n\n"
                  f"〈{song['title']}〉에는 코드 기호가 없어 반주 음표로 기본 화음을 추정했어요. 전위와 텐션은 비교하지 않았어요. [2]")
        del facts["코드 종류와 근음 대비 베이스 간격까지 같은 수"]
    return {"mode": "similar_progressions", "inferred": inferred, "comparison": {"kind": "chords", "pairs": pairs}, "answer": answer, "insufficient": False, "sources": sources,
            "song_scores": [{**others[key], "shared_chords": matches[key][0][0]} for key in ranked],
            "evidence": [{"citation": f"[{i}]", "data": {**facts, "아티스트": source["artist"], "출처": source["label"]}}
                         for i, source in enumerate(sources, 1)]}
