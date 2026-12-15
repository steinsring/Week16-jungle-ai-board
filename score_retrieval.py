"""Read score parts, compare sequences of indexed bars, and inspect original note onsets."""
import math
import os
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import combinations

from score_analysis import ANALYSIS_VERSION, PART_LABELS, note_position, unpack
from score_notation import midi_pitch
from score_phrases import fetch_score_marks
from score_vectors import FEATURE_VERSION, PERCUSSION_CHANNELS, SLOTS
from song_score_search import pitches
from song_score_sections import SCORE_READ_ERRORS

DRUMS = {
    35: "어쿠스틱 킥", 36: "킥", 37: "사이드스틱", 38: "스네어", 39: "클랩", 40: "전자 스네어",
    41: "낮은 플로어 탐", 42: "닫힌 하이햇", 43: "높은 플로어 탐", 44: "페달 하이햇",
    45: "로우 탐", 46: "열린 하이햇", 47: "로우 미드 탐", 48: "하이 미드 탐",
    49: "크래시", 50: "하이 탐", 51: "라이드", 52: "차이나", 53: "라이드 벨",
    54: "탬버린", 55: "스플래시", 56: "카우벨", 57: "크래시 2", 59: "라이드 2", 128: "미확인 타악기",
}
PART_ALIASES = {"guitar": ("guitar", "acoustic-guitar"), "piano": ("piano", "keyboard"), "vocals": ("vocals", "vocal")}


def empty(reason):
    return {"mode": "score_section", "answer": reason, "insufficient": True,
            "song_scores": [], "sources": [], "evidence": []}


def instrument_name(channel):
    return DRUMS.get(channel, f"타악기 MIDI {channel}")


@dataclass
class Part:
    song: dict
    edition: dict
    rows: list

    @cached_property
    def marks(self):
        base = os.environ.get("SONG_SOURCE_BASE_URL", "").strip()
        if not base:
            return {}
        try:
            marks, _ = fetch_score_marks(base, self.song["id"], self.edition["score_id"], self.edition["model_sha"])
            return {m["loc"]["bar"]: m["label"] for m in marks if m["loc"]["q"] == 0}
        except SCORE_READ_ERRORS:
            return {}

    @cached_property
    def attacks(self):
        return [sum(zlib.decompress(row["rhythm_vector"])[::2]) if row["percussion_vector"] else
                note_data(row)["attacks"] for row in self.rows]

    def start(self, label):
        matches = [i for i, row in enumerate(self.rows) if row["bar_label"] == str(label)]
        if len(matches) != 1:
            raise ValueError(f"악보에서 {label}마디를 한 곳으로 특정할 수 없어요.")
        return matches[0]

    def label(self, start, length=1):
        label = self.rows[start]["bar_label"]
        if length > 1:
            label += "–" + self.rows[start + length - 1]["bar_label"]
        return label + "마디"

    def source(self, start, length, kind):
        row = self.rows[start]
        loc = note_position(row["part_id"], row["bar_index"], 0)
        return {"id": self.song["id"], "title": self.song["title"],
                "label": f"{row['name']} · {kind} · {self.label(start, length)}",
                "clip": {"score_id": row["score_id"], "preferred_part": row["part_id"], "spans": [{"start": loc}]}}


def load_part(database, song, instrument, *, score_id=None, part_id=None):
    names = PART_ALIASES.get(instrument, (instrument,))
    with database.connection() as conn:
        editions = conn.execute(f"""SELECT p.*, m.model_sha, m.title AS edition_title, a.timeline, count(*) AS measures
            FROM score_parts p JOIN score_models m USING(song_id, score_id)
            JOIN score_analyses a USING(song_id, score_id)
            JOIN score_bars b USING(song_id, score_id, part_id)
            WHERE p.song_id=? AND m.feature_version=? AND a.version=?
              AND p.instrument IN ({','.join('?' for _ in names)})
            GROUP BY p.score_id,p.part_id ORDER BY measures DESC,p.score_id,p.name,p.part_id""",
            (song["id"], FEATURE_VERSION, ANALYSIS_VERSION, *names)).fetchall()
        candidates = [e for e in editions if (score_id is None or score_id == e["score_id"])
                      and (part_id is None or part_id == e["part_id"])]
        if not candidates:
            raise ValueError(f"〈{song['title']}〉에서 지정한 {PART_LABELS.get(instrument, instrument)} 악보를 찾지 못했어요.")
        selected = dict(candidates[0])
        selected["available"] = [{k: row[k] for k in ("name", "part_id", "score_id")} for row in editions]
        rows = conn.execute("""SELECT b.*,p.name FROM score_bars b JOIN score_parts p USING(song_id, score_id, part_id)
            WHERE b.song_id=? AND b.score_id=? AND b.part_id=? ORDER BY b.bar_index""",
            (song["id"], selected["score_id"], selected["part_id"])).fetchall()
    if any(row["bar_index"] != i for i, row in enumerate(rows)):
        raise ValueError("악보 색인에 마디가 누락되어 있어요.")
    return Part(song, selected, rows)


def evidence_result(items):
    sources, evidence, fallback, songs = [], [], [], {}
    for i, (part, start, length, kind, data, summary) in enumerate(items, 1):
        songs[part.song["id"]] = part.song
        source = part.source(start, length, kind)
        if "measures" in data:
            source["overview"] = True
        if "bars" in data:
            source["bars"] = data["bars"]
        source["label"] = f"[{i}] " + source["label"]
        sources.append(source)
        evidence.append({"citation": f"[{i}]", "range": part.label(start, length), "part": part.edition["name"],
                         "text": summary, "data": data})
        fallback.append(f"{summary} [{i}]")
    return {"mode": "score_section", "answer": "\n\n".join(fallback), "insufficient": False,
            "song_scores": list(songs.values()), "sources": sources, "evidence": evidence}


def describe_part(part):
    active = [i for i, hits in enumerate(part.attacks) if hits]
    if not active:
        return empty("이 파트에는 분석할 수 있는 음표 시작점이 없어요.")
    timeline = unpack(part.edition["timeline"])
    tempos = sorted({round(seg[2], 3) for bar in timeline for seg in bar["segments"] if seg[2]})
    meters = sorted({f"{r['meter_beats']:g}/{r['meter_beat_type']:g}" for r in part.rows})
    first = active[0]
    counts = Counter(part.attacks[i] for i in active)
    groups = []
    marks = sorted(i for i in part.marks if 0 <= i < len(part.rows))
    for start, end in zip(marks, marks[1:] + [len(part.rows)]):
        section = part.attacks[start:end]
        groups.append({"range": part.label(start, end-start), "mark": part.marks[start],
                       "mean_attacks_per_bar": round(sum(section) / len(section), 2)})
    facts = {"measures": len(part.rows), "active_measures": len(active), "meter": meters, "quarter_bpm": tempos,
             "mean_attacks_per_bar": round(sum(part.attacks) / len(part.rows), 2),
             "first_attack_bar": part.rows[first]["bar_label"],
             "distribution": [{"attacks_per_bar": hits, "number_of_bars": n} for hits, n in counts.most_common(4)],
             "sections": groups[:36],
             "available_parts": part.edition["available"][:12],
             "count_unit": "마디별 음 시작 수. 같은 시각·같은 기보 음높이는 한 번만 세고 타악기 동시타는 각각 센다."}
    name = part.edition["name"]
    summary = f"{name}에서 새 음이 시작되는 마디는 총 {len(part.rows)}마디 중 {len(active)}마디예요. 첫 진입은 {part.label(first)}예요."
    result = evidence_result([(part, first, len(part.rows)-first, "파트 개요", facts, summary)])
    # Return navigable anchors, keeping the raw events for a targeted follow-up.
    example = pattern_match(part, part, 4)
    if example["sources"]:
        facts["example_ranges"] = example["evidence"][0]["data"]["comparison"]["ranges"]
    return result


def note_onsets(row):
    """Resolve instrument names on the indexed grid, retain exact offsets for timing."""
    percussion = row["percussion_vector"]
    # Recover normalized GM channels from the index, retaining sub-slot offsets from the score.
    channels = defaultdict(set)
    if percussion:
        for j, value in enumerate(zlib.decompress(percussion)):
            if value:
                slot, channel = divmod(j, PERCUSSION_CHANNELS)
                channels[slot].add(channel)
    for event in unpack(row["event_timing"]):
        offset = event.get("offset", 0)
        if (event["type"] != "note" or any(event.get(k) for k in ("isRest", "isCue", "isGrace", "grace"))
                or (event.get("tie") or {}).get("stop") or event.get("duration", 0) <= 0
                or not 0 <= offset < row["duration"]):
            continue
        if percussion:
            possible = channels[int(offset * SLOTS / row["duration"])]
            raw = event.get("midiUnpitched")
            if raw in possible:
                channel = raw
            elif isinstance(raw, int) and raw - 1 in possible:
                channel = raw - 1
            else:
                channel = next(iter(possible)) if len(possible) == 1 else 128
            yield event, instrument_name(channel)
        else:
            midi = midi_pitch(event.get("pitch"))
            yield event, pitches(midi) if midi is not None else "음높이 미상"


def note_data(row):
    lanes = defaultdict(list)
    moments = defaultdict(set)
    for event, lane in note_onsets(row):
        offset = event.get("offset", 0)
        beat = round(1 + offset / row["divisions"] * row["meter_beat_type"] / 4, 5)
        moments[offset].add(lane)
        # Paired notation and tablature often encode the same note on two staves.
        if row["percussion_vector"] or lane == "음높이 미상" or beat not in lanes[lane]:
            lanes[lane].append(beat)
    attacks = sum(map(len, lanes.values()))
    regular = {}
    for lane, beats in lanes.items():
        times = sorted(set(beats))
        if len(times) < 3:
            continue
        step = times[1] - times[0]
        unit = row["meter_beat_type"] / step
        if (all(abs(b - a - step) < .0001 for a, b in zip(times, times[1:]))
                and round(unit) in (1, 2, 4, 8, 16, 32, 64) and abs(round(unit) - unit) < .0001):
            regular[lane] = f"{times[0]}박부터 {round(unit)}분음표 간격"
    extra = {}
    if row["percussion_vector"]:
        # Use exact onsets, including every pair contained in a three-way hit.
        pairs = defaultdict(list)
        for offset, voices in sorted(moments.items()):
            beat = round(1 + offset / row["divisions"] * row["meter_beat_type"] / 4, 5)
            for a, b in combinations(sorted(voices), 2):
                pairs[f"{a} + {b}"].append(beat)
        extra["동시타"] = {pair: {"횟수": len(beats), "박": beats} for pair, beats in pairs.items()}
    return {"bar": row["bar_label"], "meter": f"{row['meter_beats']:g}/{row['meter_beat_type']:g}", **extra,
            "attacks": attacks, "distinct_onsets": len(moments),
            "counts": {k: len(v) for k, v in lanes.items()}, "regular_spacing": regular,
            "beats": {k: sorted(v)[:48] for k, v in list(lanes.items())[:24]},
            "truncated": any(len(v) > 48 for v in lanes.values()) or len(lanes) > 24}


def bar_item(part, start, size):
    rows = [note_data(row) for row in part.rows[start:start + size]]
    data = {"unit": "마디 첫 박=1. 타악기별 또는 기보 음높이별 시작 박. 같은 시각의 음만 동시 발음. 같은 박의 같은 기보 음높이는 한 번 집계", "bars": rows}
    if any("동시타" in row for row in rows):
        data["동시타 기준"] = "목록에 없는 두 악기의 동시타는 0회다. 세 악기가 동시에 나면 세 조합 모두 포함한다."
    summary = f"{part.label(start, size)}의 마디별 음 시작 수는 " + ", ".join(str(r["attacks"]) for r in rows) + "개예요."
    sample = next((row for row in rows if row["beats"]), None)
    if sample:
        lanes = [f"{name}({', '.join(f'{v:g}' for v in beats[:12])}박)" for name, beats in list(sample["beats"].items())[:5]]
        summary += f" {sample['bar']}마디의 시작 박 예시로 " + ", ".join(lanes) + "을 확인했어요."
    return part, start, size, "노트", data, summary


def vector(row):
    """Sparse vector over onset slots plus GM drum lanes or pitch classes."""
    rhythm = zlib.decompress(row["rhythm_vector"])[::2]
    values = {i: v for i, v in enumerate(rhythm) if v}
    percussion = row["percussion_vector"]
    extra = percussion or row["pitch_vector"]
    if extra:
        detail = zlib.decompress(extra)
        if not percussion:
            detail = b"".join(detail[i:i+12] for i in range(0, len(detail), 24))
        values.update({SLOTS+i: v for i, v in enumerate(detail) if v})
    norm = math.sqrt(sum(v*v for v in values.values()))
    return {i: v/norm for i, v in values.items()}


def cosine(left, right):
    """Dot product of two normalized sparse bar vectors."""
    return min(1.0, sum(v * right.get(i, 0) for i, v in left.items()))


def pattern_source(part, start, size, role):
    source = part.source(start, size, role)
    last = start + size - 1
    timeline = unpack(part.edition["timeline"])
    source["clip"]["spans"][0]["end"] = note_position(part.edition["part_id"], last, timeline[last]["quarters"])
    tempos = {seg[2] for bar in timeline[start:last + 1] for seg in bar["segments"] if seg[2]}
    source.update(artist=part.song.get("artist", ""), range=part.label(start, size),
                  bpm=next(iter(tempos)) if len(tempos) == 1 else None)
    return source


def pattern_pair(part, target, a, b, size):
    pair = [pattern_source(part, a, size, "기준 패턴"), pattern_source(target, b, size, "비교 패턴")]
    if part.edition["instrument"] == "drums":
        for source in pair:
            source["extra_hits"] = []
        for left, right in zip(part.rows[a:a+size], target.rows[b:b+size]):
            hits = []
            for row in (left, right):
                attacks = [(event.get("offset", 0), name) for event, name in note_onsets(row)]
                offsets = {t: k for k, t in enumerate(sorted({t for t, _ in attacks}))}
                hits.append({(round(t / row["divisions"], 6), name): offsets[t] for t, name in attacks})
            for i, row in enumerate((left, right)):
                for pos, name in sorted(hits[i].keys() - hits[1-i].keys()):
                    beat = round(1 + pos * row["meter_beat_type"] / 4, 4)
                    pair[i]["extra_hits"].append([row["bar_label"], hits[i][pos, name], name, beat])
    return pair


def pattern_match(part, target, size, anchor=None, destination=None):
    """Rank nonoverlapping runs by mean per-bar cosine. Silent bars give no evidence."""
    left = [vector(row) for row in part.rows]
    right = left if part is target else [vector(row) for row in target.rows]
    starts = range(len(left)-size+1) if anchor is None else [anchor]
    comparisons = range(len(right)-size+1) if destination is None else [destination]
    marks = part.marks if anchor is None else {}
    other_marks = target.marks if marks else {}
    best = None
    for a in starts:
        if not all(left[a:a+size]):
            continue
        for b in comparisons:
            if part is target and (abs(b-a) < size or (anchor is None and destination is None and b < a)):
                continue
            if not all(right[b:b+size]):
                continue
            dots = []
            for k in range(size):
                x, y = part.rows[a+k], target.rows[b+k]
                if (x["meter_beats"], x["meter_beat_type"]) != (y["meter_beats"], y["meter_beat_type"]):
                    break
                dots.append(cosine(left[a+k], right[b+k]))
            if len(dots) == size:
                score = round(min(1.0, sum(dots) / size), 6)
                rank = (score, a in marks and b in other_marks, sum(part.attacks[a:a+size]), -a, -b)
                if best is None or rank > best[0]:
                    best = (rank, a, b)
    if not best or (best[0][0] <= 0 and destination is None):
        return empty("박자가 맞고 음이 있는 비교 구간을 찾지 못했어요. 비교 길이를 줄이거나 다른 마디를 선택해 주세요.")
    rank, a, b = best
    same = all(all(x[key] == y[key] for key in ("rhythm_vector", "pitch_vector", "percussion_vector"))
               for x, y in zip(part.rows[a:a+size], target.rows[b:b+size]))
    left_label, right_label = part.label(a, size), target.label(b, size)
    comparison = {"mean_cosine": rank[0], "identical_indexed_vectors": same, "length": size,
                  "method": "같은 박자에서 마디당 48칸의 시작 타수와 타악기 종류 또는 음높이 클래스. 템포와 강약은 제외",
                  "ranges": [left_label, right_label]}
    items = []
    for p, start, kind in ((part, a, "기준 패턴"), (target, b, "비교 패턴")):
        info = {"comparison": comparison, "start_mark": p.marks.get(start),
                "attacks_per_bar": p.attacks[start:start+size]}
        summary = f"〈{p.song['title']}〉 {kind}은 {p.label(start, size)}예요."
        if items:
            summary += f" 마디별 코사인 유사도 평균은 {rank[0]}이에요."
        items.append((p, start, size, kind, info, summary))
    result = evidence_result(items)
    if part is not target:
        pair = pattern_pair(part, target, a, b, size)
        for item, side in zip(result["evidence"], pair):
            item["data"]["BPM"] = side["bpm"]
            if "extra_hits" in side:
                extra = side["extra_hits"]
                item["data"]["상대편에 없는 타격 수"] = dict(Counter(row[2] for row in extra))
                item["data"]["추가 타격 예시"] = [f"{label}마디 {beat:g}박 {name}"
                                                    for label, _, name, beat in extra[:8]]
                item["data"]["구간 전체 합계로 같은 악기와 박에 일치한 타격 수"] = sum(item["data"]["attacks_per_bar"]) - len(extra)
        for source, side in zip(result["sources"], pair):
            source.update({k: side[k] for k in ("clip", "artist", "range", "bpm")})
        result["comparison"] = {"kind": "pattern", "pairs": [pair]}
    return result


def retrieve(database, songs, name, args, target_songs=None):
    if len(songs) != 1 or (target_songs is not None and len(target_songs) != 1):
        return empty("곡과 아티스트를 확인해 악보를 하나로 좁혀 주세요.")
    try:
        part = load_part(database, songs[0], args["part"], score_id=args.get("score_id"), part_id=args.get("part_id"))
        if name == "inspect_score_part":
            return describe_part(part)
        start = part.start(args["start_bar"]) if "start_bar" in args else None
        size = args.get("length", 1 if name == "get_score_bars" else 4)
        if start is not None and start + size > len(part.rows):
            return empty("요청한 구간이 악보의 마지막 마디를 넘어요.")
        if name == "get_score_bars":
            return evidence_result([bar_item(part, start, size)])
        target = part
        if target_songs and target_songs[0]["id"] != songs[0]["id"]:
            target = load_part(database, target_songs[0], args["part"])
        destination = target.start(args["target_bar"]) if "target_bar" in args else None
        if destination is not None and destination + size > len(target.rows):
            return empty("비교 구간이 대상 악보의 마지막 마디를 넘어요.")
        result = pattern_match(part, target, size, start, destination)
        if target is not part and not result["insufficient"]:
            left, right = result["sources"]
            score = result["evidence"][0]["data"]["comparison"]["mean_cosine"]
            result["answer"] = (f"〈{left['title']}〉 {left['range']}와 〈{right['title']}〉 {right['range']}의 "
                                f"{PART_LABELS.get(args['part'], args['part'])} 패턴은 마디별 평균 코사인 유사도가 **{score:g}**예요. [1][2] "
                                "선택한 구간의 비교이며 템포와 강약은 제외했어요.")
            if args["part"] == "drums":
                for i, item in enumerate(result["evidence"], 1):
                    extra = item["data"]["추가 타격 예시"]
                    if extra:
                        result["answer"] += f"\n\n〈{result['sources'][i-1]['title']}〉 악보에는 " + ", ".join(extra) + f" 타격이 추가로 있어요. [{i}]"
        return result
    except ValueError as error:
        return empty(str(error))
