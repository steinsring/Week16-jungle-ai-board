"""Retrieve vocal phrases in other scores on a musical grid, independent of key and tempo."""
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import groupby, product

import json
import numpy as np

from score_retrieval import empty, pattern_source, load_part
from score_analysis import unpack
from score_syllables import lyric_lead
from score_vectors import SLOTS
from song_score_search import pitches
from vocal_passages import EPSILON, load_vocal_notes, timed_notes


@dataclass
class Phrase:
    start: int
    changes: list
    contour: np.ndarray
    attacks: np.ndarray

    @cached_property
    def motifs(self):
        # Index stretches of four changing pitches by relative bar and direction.
        shape = [(n.start["bar"] - self.start, next_note.pitch > n.pitch)
                 for n, next_note in zip(self.changes, self.changes[1:])]
        index = defaultdict(list)
        for x in range(len(shape) - 2):
            index[tuple(shape[x:x+3])].append(x)
        return index


def phrases(part, clock, notes, size, anchor=None):
    """One voice per window. Ties are already merged by load_vocal_notes."""
    voices = defaultdict(list)
    for note in notes:
        voices[note.lane].append(note)
    meter = [(r["meter_beats"], r["meter_beat_type"], bar["quarters"])
             for r, bar in zip(part.rows, clock)]
    starts = range(len(clock) - size + 1) if anchor is None else [anchor]
    groups = defaultdict(list)

    def slot(point):
        i = point["bar"]
        return i * SLOTS + round(SLOTS * point["q"] / clock[i]["quarters"])

    for voice in voices.values():
        heights = np.full(len(clock) * SLOTS, np.nan, dtype=np.float32)
        attacks = np.zeros_like(heights)
        ambiguous = set()
        by_bar = [[] for _ in clock]
        last = None
        for note in voice:
            i = note.start["bar"]
            if last and note.onset < last.release - EPSILON:
                ambiguous.update(range(i, min(last.end["bar"], note.end["bar"]) + 1))
            if last is None or last.release < note.release:
                last = note
            begin = min(slot(note.start), (i + 1) * SLOTS - 1)
            heights[begin:max(begin + 1, slot(note.end))] = note.pitch
            attacks[begin] = 1
            by_bar[i].append(note)

        for i in starts:
            if i + size > len(clock) or not ambiguous.isdisjoint(range(i, i + size)):
                continue
            bars = by_bar[i:i + size]
            # A few isolated notes or a single repeated pitch are not a melody.
            if sum(bool(b) for b in bars) * 4 < size * 3 or sum(map(len, bars)) < max(4, 2 * size):
                continue
            changes = [next(g) for _, g in groupby((n for bar in bars for n in bar), key=lambda n: n.pitch)]
            if len(changes) < 4:
                continue
            span = slice(i * SLOTS, (i + size) * SLOTS)
            contour = heights[span].copy()
            sung = np.isfinite(contour)
            contour[sung] -= contour[sung].mean()
            contour[~sung] = 0
            groups[tuple(meter[i:i + size])].append(Phrase(i, changes, contour, attacks[span]))
    return groups


def similarity(a, b):
    """Symmetric normalized dot product. Penalize very different pitch excursions."""
    left, right = np.stack(a), np.stack(b)
    energy = (left ** 2).sum(axis=1)[:, None] + (right ** 2).sum(axis=1)
    return 2 * (left @ right.T) / np.maximum(energy, 1e-8)


def shared_motif(a, b):
    """Find an audible example: consecutive pitch changes in the same direction,
    at most a quaver apart on the two grids and within a semitone in interval size."""
    best = None
    for key in sorted(a.motifs.keys() & b.motifs.keys()):
        for x, y in product(a.motifs[key], b.motifs[key]):
            shift = b.changes[y].pitch - a.changes[x].pitch
            error = 0
            for k, (left, right) in enumerate(zip(a.changes[x:], b.changes[y:])):
                if (left.start["bar"] - a.start != right.start["bar"] - b.start
                        or abs(left.start["q"] - right.start["q"]) > .5):
                    break
                if k:
                    step = left.pitch - a.changes[x + k - 1].pitch
                    other = right.pitch - b.changes[y + k - 1].pitch
                    if step * other <= 0 or abs(step - other) > 1 or abs(right.pitch - left.pitch - shift) > 1:
                        break
                error += abs(right.pitch - left.pitch - shift) + abs(left.start["q"] - right.start["q"])
                if k >= 3 and (best is None or (k, -error) > best[:2]):
                    best = k, -error, x, y
    if best:
        k, _, x, y = best
        return a.changes[x:x+k+1], b.changes[y:y+k+1]


def best_pair(reference, candidates):
    best = None
    for meter in sorted(reference.keys() & candidates.keys()):
        left, right = reference[meter], candidates[meter]
        contour = similarity([p.contour for p in left], [p.contour for p in right])
        rhythm = similarity([p.attacks for p in left], [p.attacks for p in right])
        scores = (2 * contour + rhythm) / 3
        # Require a positive contour match and a verifiable melodic figure.
        scores[contour <= 0] = 0
        for index in np.argsort(-scores, axis=None, kind="stable"):
            x, y = divmod(int(index), len(right))
            score = float(scores[x, y])
            if score <= 0 or (best and score <= best[0]):
                break
            motif = shared_motif(left[x], right[y])
            if motif:
                best = score, left[x].start, right[y].start, motif
                break
    return best


def melody_source(part, start, size, motif, role):
    source = pattern_source(part, start, size, role)
    if part.edition.get("lyric_lead"):
        source["lyric_lead"] = True
        source["label"] = f"{role} · 가사가 붙은 선율 · {source['range']}"
    point = motif[0].start
    row = part.rows[point["bar"]]
    beat = 1 + point["q"] * row["meter_beat_type"] / 4
    source["motif"] = {"at": f"{row['bar_label']}마디 {beat:.4g}박",
                       "notes": [pitches(n.pitch) for n in motif],
                       "intervals": [b.pitch - a.pitch for a, b in zip(motif, motif[1:])]}
    return source


def listening_guide(a, b):
    """Keep titles, exact intervals and citation roles bound to the retrieved pair."""
    left, right = a["motif"], b["motif"]
    first, second = left["intervals"], right["intervals"]
    runs = [(up, len(list(group))) for up, group in groupby(first, key=lambda n: n > 0)]
    motion = []
    for i, (up, count) in enumerate(runs):
        times = "" if count == 1 else f"{count}번 "
        motion.append(times + (("올라" if up else "내려") + ("가요" if i == len(runs)-1 else "갔다가")))
    intro = (f"**{b['artist']} 〈{b['title']}〉 {b['range']}**를 들어 보세요. [1] "
             f"〈{a['title']}〉 {a['range']}와 보컬 선율이 닮았어요. [2]")
    where = (f"〈{a['title']}〉에서는 {left['at']}, 〈{b['title']}〉에서는 {right['at']}부터 "
             f"보컬이 {' '.join(motion)}.")
    different = [i for i, (x, y) in enumerate(zip(first, second)) if x != y]
    if different:
        i = different[-1]
        step = "마지막" if i == len(first)-1 else f"{i+1}번째"
        where += (f" {step} {'상행' if first[i] > 0 else '하행'} 폭은 〈{a['title']}〉에서 {abs(first[i]):g}반음, "
                  f"〈{b['title']}〉에서 {abs(second[i]):g}반음이에요.")
    else:
        where += " 이 구절은 음이 움직이는 간격도 같아요."
    return intro + "\n\n" + where + " [1][2]"


def melody_notes(database, song):
    vocal = load_vocal_notes(database, song, None, None)
    if vocal:
        return vocal
    with database.connection() as conn:
        rows = conn.execute("""SELECT a.score_id, a.lyrics AS streams, s.lyrics FROM score_analyses a
             JOIN song_documents s ON a.song_id=s.id WHERE a.song_id=? ORDER BY a.score_id""",
             (song["id"],)).fetchall()
        for row in rows:
            staff, anchors = lyric_lead(unpack(row["streams"]), json.loads(row["lyrics"]))
            if not staff:
                continue
            entry = conn.execute("""SELECT instrument FROM score_parts
                WHERE song_id=? AND score_id=? AND part_id=?""", (song["id"], row["score_id"], staff)).fetchone()
            if not entry or entry["instrument"] in ("vocals", "vocal", "drums"):
                continue
            try:
                part = load_part(database, song, entry["instrument"], score_id=row["score_id"], part_id=staff)
            except ValueError:
                continue
            clock = unpack(part.edition["timeline"])
            if len(clock) != len(part.rows) or any(not b.get("seconds") for b in clock):
                continue
            # Avoid comparing a solo, fill or accompaniment on the same staff.
            notes = [n for n in timed_notes(part.rows, clock) if (n.start["bar"], n.start["q"]) in anchors]
            if notes:
                part.edition["lyric_lead"] = True
                return part, clock, notes
    return None


def find_similar_melodies(database, songs, catalog, start_bar=None, length=4):
    if len(songs) != 1:
        return empty("기준곡을 한 곡으로 정할 수 있도록 곡명과 가수를 알려 주세요.")
    song, = songs
    loaded = melody_notes(database, song)
    if not loaded:
        return empty(f"〈{song['title']}〉에서 비교할 보컬 악보를 확인하지 못했어요.")
    base = loaded[0]
    try:
        anchor = base.start(start_bar) if start_bar is not None else None
    except ValueError as error:
        return empty(str(error))
    reference = phrases(*loaded, length, anchor)
    if not reference:
        return empty(f"〈{song['title']}〉의 요청 범위에서 음높이 변화가 충분한 {length}마디 보컬 구간을 찾지 못했어요.")
    ranked = []
    compared = 0
    for other in catalog:
        if other["id"] == song["id"]:
            continue
        target = melody_notes(database, other)
        if not target:
            continue
        candidates = phrases(*target, length)
        if reference.keys().isdisjoint(candidates):
            continue
        compared += 1
        found = best_pair(reference, candidates)
        if found:
            score, i, j, (left, right) = found
            pair = [melody_source(base, i, length, left, "기준곡 보컬"),
                    melody_source(target[0], j, length, right, "비교곡 보컬")]
            ranked.append((score, other, pair))
    if not ranked:
        return empty(f"〈{song['title']}〉와 박자가 맞는 다른 {compared}곡을 비교했지만 비슷한 보컬 선율을 찾지 못했어요.")
    ranked.sort(key=lambda item: -item[0])
    score, _, (a, b) = ranked[0]
    answer = listening_guide(a, b)
    sources = [b, a]
    for i, item in enumerate(sources, 1):
        if item.get("lyric_lead"):
            answer += f"\n\n〈{item['title']}〉의 경우 가사 전체가 붙은 파트에서 음절이 시작되는 음을 비교했어요. [{i}]"
    facts = {"비교한 다른 곡 수": compared, "비교한 마디 수": length, "유사도": round(score, 5),
             "비교 기준": "구간 평균을 뺀 보컬 음높이 흐름과 음 시작 위치. 같은 높이의 연속음은 선율 예시에서 하나로 표시"}
    details = {
        "notes": "\n".join(f"- 〈{s['title']}〉 " + " → ".join(s["motif"]["notes"]) + f" [{i}]"
                           for i, s in enumerate(sources, 1)),
        "score": (f"박자가 맞고 비교할 보컬 구간이 있는 다른 {compared}곡 중 가장 가까웠어요. "
                  f"두 구간의 유사도는 {score:.3f}이에요. 음높이 흐름에 두 배의 가중치를 두고 "
                  "음이 시작되는 위치도 함께 비교했어요. [1][2]"),
    }
    evidence = [{"citation": f"[{i}]", "data": {**facts, "가수": s["artist"], "마디": s["range"],
                  "닮은 구절 시작": s["motif"]["at"], "음높이 변화": s["motif"]["notes"],
                  "선율": [f"{abs(n):g}반음 " + ("상승" if n > 0 else "하강") for n in s["motif"]["intervals"]]}}
                for i, s in enumerate(sources, 1)]
    return {"mode": "similar_melodies", "comparison": {"kind": "melody", "pairs": [p for _, _, p in ranked]},
            "sources": sources, "evidence": evidence, "answer": answer, "details": details, "insufficient": False,
            "song_scores": [s for _, s, _ in ranked]}
