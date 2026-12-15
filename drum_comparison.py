"""Find a playable pair of rhythm phrases on the indexed score clocks."""
from itertools import groupby
from operator import itemgetter

from functools import cached_property
import zlib

import numpy as np

from score_analysis import ANALYSIS_VERSION, PART_LABELS, unpack
from score_retrieval import PART_ALIASES, Part, empty, evidence_result, load_part, pattern_match, pattern_pair, vector
from score_vectors import FEATURE_VERSION, SLOTS


def onset_vector(row):
    # Count a strummed chord once, independently of voicing and string count.
    raw = zlib.decompress(row["rhythm_vector"])[::2]
    slots = [i for i, value in enumerate(raw) if value]
    return {slot: 1 / np.sqrt(len(slots)) for slot in slots}


class RhythmPart(Part):
    @cached_property
    def onsets(self):
        return [onset_vector(row) for row in self.rows]


def windows(part, size, anchor=None):
    clock = unpack(part.edition["timeline"])
    starts = range(len(part.rows) - size + 1) if anchor is None else [anchor]
    for i in starts:
        rows = part.rows[i:i+size]
        seconds = [m["seconds"] for m in clock[i:i+size]]
        if len(rows) != size or len(seconds) != size or not all(seconds):
            continue
        meter = tuple((r["meter_beats"], r["meter_beat_type"]) for r in rows)
        if not all(r["bar_index"] == i + j for j, r in enumerate(rows)):
            continue
        if part.edition["instrument"] == "drums":
            if not all(r["percussion_vector"] for r in rows):
                continue
        else:
            counts = [len(part.onsets[k]) for k in range(i, i + size)]
            if not all(counts) or sum(counts) < 2 * size:
                continue
        yield i, meter, sum(seconds)


def find_similar_drums(database, songs, catalog, start_bar=None, length=4):
    if len(songs) != 1:
        return empty("기준곡을 하나로 정할 수 있도록 가수와 곡 제목을 알려 주세요.")
    try:
        base = load_part(database, songs[0], "drums")
        anchor = base.start(start_bar) if start_bar is not None else None
    except ValueError as exc:
        return empty(str(exc))
    best = {}
    songs_by_id = {s["id"]: s for s in catalog}
    collect_matches(database, base, length, anchor, songs_by_id, best, ("drums",))
    return finish(database, songs_by_id, best, length, "drums")


def find_similar_rhythms(database, songs, catalog, part, start_bar=None, length=4):
    if len(songs) != 1:
        return empty("비교할 기준곡 한 곡을 알려 주세요.")
    try:
        first = load_part(database, songs[0], part)
    except ValueError as exc:
        return empty(str(exc))
    best = {}
    songs_by_id = {s["id"]: s for s in catalog}
    for staff in first.edition["available"]:
        base = load_part(database, songs[0], part, score_id=staff["score_id"], part_id=staff["part_id"])
        try:
            anchor = base.start(start_bar) if start_bar is not None else None
        except ValueError:
            continue
        collect_matches(database, base, length, anchor, songs_by_id, best, PART_ALIASES.get(part, (part,)))
    return finish(database, songs_by_id, best, length, part)


def collect_matches(database, base, length, anchor, songs_by_id, best, instruments):
    drums = instruments == ("drums",)
    base = RhythmPart(base.song, base.edition, base.rows)
    queries = list(windows(base, length, anchor))
    if not queries:
        return
    # Only dimensions present in A contribute to the dot product. Normalize
    # before projecting, so additional hits on B still reduce similarity.
    vectors = [vector(row) for row in base.rows] if drums else base.onsets
    columns = {key: n for n, key in enumerate(sorted(set().union(*vectors)))}

    def project(rows):
        matrix = np.zeros((len(rows), len(columns)))
        for i, values in enumerate(rows):
            for key, value in values.items():
                if key in columns:
                    matrix[i, columns[key]] = value
        return matrix

    reference = project(vectors)
    by_meter = {}
    for i, meter, seconds in queries:
        by_meter.setdefault(meter, []).append((i, seconds))
    with database.connection() as conn:
        editions = conn.execute(f"""SELECT p.*, a.timeline FROM score_parts p
            JOIN score_models m USING(song_id,score_id) JOIN score_analyses a USING(song_id,score_id)
            WHERE p.instrument IN ({','.join('?' for _ in instruments)}) AND p.song_id!=? AND m.feature_version=? AND a.version=?
            ORDER BY p.song_id,p.score_id,p.part_id""", (*instruments, base.song["id"], FEATURE_VERSION, ANALYSIS_VERSION))
        for edition in editions:
            key = edition["song_id"]
            if key not in songs_by_id:
                continue
            bars = conn.execute("""SELECT b.*, ? AS name FROM score_bars b
                WHERE song_id=? AND score_id=? AND part_id=? ORDER BY bar_index""",
                (edition["name"], key, edition["score_id"], edition["part_id"])).fetchall()
            other = RhythmPart(songs_by_id[key], dict(edition), bars)
            matches = [(j, m, d) for j, m, d in windows(other, length) if m in by_meter]
            if not matches:
                continue
            scores = reference @ project([vector(row) for row in bars] if drums else other.onsets).T
            # Sum diagonals to keep all consecutive bars in order.
            runs = sum(scores[k:k+len(vectors)-length+1, k:k+len(bars)-length+1] for k in range(length)) / length
            for meter, group in groupby(sorted(matches, key=itemgetter(1)), key=itemgetter(1)):
                left, t1 = map(np.array, zip(*by_meter[meter]))
                right, t2 = map(np.array, zip(*[(j, d) for j, _, d in group]))
                ratio = np.minimum(t1[:, None], t2) / np.maximum(t1[:, None], t2)
                similarity = runs[np.ix_(left, right)]
                weighted = similarity * ratio
                x, y = np.unravel_index(weighted.argmax(), weighted.shape)
                rank = float(weighted[x, y])
                if rank <= 0 or (key in best and rank <= best[key][0]):
                    continue
                a, b = int(left[x]), int(right[y])
                best[key] = rank, pattern_pair(base, other, a, b, length), edition, a, b, base


def shared_onsets(left, right):
    """Count grid positions per corresponding bar, not distinct slots across the phrase."""
    counts = [len(a.keys() & b.keys()) for a, b in zip(left, right)]
    total = sum(len(a.keys() | b.keys()) for a, b in zip(left, right))
    return sum(counts), total


def finish(database, songs_by_id, best, length, part):
    if not best:
        return empty(f"같은 박자에서 {PART_LABELS[part]} 리듬을 비교할 수 있는 다른 곡을 찾지 못했어요.")
    ranked = sorted(best, key=lambda key: best[key][0], reverse=True)
    _, pair, edition, a, b, base = best[ranked[0]]
    target = load_part(database, songs_by_id[ranked[0]], part,
                       score_id=edition["score_id"], part_id=edition["part_id"])
    if part == "drums":
        result = pattern_match(base, target, length, a, b)
        result["mode"] = "similar_drums"
    else:
        target = RhythmPart(target.song, target.edition, target.rows)
        common, total = shared_onsets(base.onsets[a:a+length], target.onsets[b:b+length])
        items = []
        for staff, start, side in ((base, a, pair[0]), (target, b, pair[1])):
            beats = [[round(1 + slot * row["meter_beats"] / SLOTS, 3) for slot in staff.onsets[i]]
                     for i, row in enumerate(staff.rows[start:start+length], start)]
            info = {"파트": staff.edition["name"], "BPM": side["bpm"], "마디별 연주 시작 박": beats,
                    "마디별 시작 시점 수": list(map(len, beats)), "화음은 한 번으로 계산": True}
            label = PART_LABELS[part] + " 리듬"
            info.update({"두 구간의 연주 시작 위치 합집합": total, "일치한 시작 위치": common,
                         "비교 범위": f"각 마디를 {SLOTS}칸으로 나눈 시작 위치만 비교, 음높이와 음 길이는 제외"})
            tempo = f" · {side['bpm']:g} BPM" if side["bpm"] else ""
            summary = f"〈{staff.song['title']}〉 {staff.label(start, length)}{tempo}의 {label}"
            if staff is base:
                counts = info["마디별 시작 시점 수"]
                summary += (f"은 매 마디 {counts[0]}번씩 음을 짚어요." if len(set(counts)) == 1
                            else f"은 마디별로 음이 시작되는 지점이 {'·'.join(map(str, counts))}개예요.")
            else:
                summary += (f"과 비교하면, 두 구간에서 음이 시작되는 위치 총 {total}곳 중 "
                            f"{common}곳이 겹쳐요. 각 마디를 {SLOTS}칸으로 나눠 비교했어요.")
            items.append((staff, start, length, label, info, summary))
        result = evidence_result(items)
        for source, side in zip(result["sources"], pair):
            source.update({key: side[key] for key in ("clip", "artist", "range", "bpm")})
        result["mode"] = "similar_rhythms"
        result["comparison"] = {"kind": "pattern"}
    result["comparison"]["pairs"] = [best[key][1] for key in ranked]
    result["song_scores"] = [songs_by_id[key] for key in ranked]
    for evidence in result["evidence"]:
        evidence["data"].update({"비교한 다른 곡 수": len(ranked), "선정 기준": "마디별 패턴 유사도 평균 × 두 구간 중 짧은 시간 / 긴 시간"})
    return result
