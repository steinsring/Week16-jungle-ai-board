import json
import re
import unicodedata

from artist_names import artist_key, artist_spellings, artists_in
from score_analysis import ANALYSIS_VERSION, PART_LABELS, lyric_key, lyric_occurrences, unpack


PART_WORDS = {
    "drums": r"드럼|타악기|drums?",
    "vocals": r"보컬|부르기|부를|가창|최고음|음역|vocals?",
    "guitar": r"기타|guitar",
    "bass": r"베이스|bass",
    "piano": r"피아노|건반|키보드|piano|keyboard",
}
NOTE_NAMES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")
HARD_DIFFICULTY = r"어려운|어려워|어렵(?:다|나요|나|죠|습니까)|힘든|hardest|difficult"
DIFFICULTY_WORDS = r"쉬운|쉬워|쉽게|쉽나|난이도|초보|입문|최고음|음역|타격\s*밀도|" + HARD_DIFFICULTY


def difficulty_parts(question):
    if not re.search(DIFFICULTY_WORDS, question.casefold()):
        return None
    query = re.sub(r"베이스\s*기타|bass\s+guitar", "베이스", question.casefold())
    parts = [part for part, pattern in PART_WORDS.items() if re.search(pattern, query)]
    if not parts and re.search(r"듣기|가사|뜻|설명해", question):
        return None
    return parts


def spoken_text(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def name_pattern(name):
    """Ignore spaces inside a normalized name, keeping punctuation literal."""
    return " ?".join(re.escape(char) for char in name if char != " ")


def score_title_candidates(question, songs):
    query = spoken_text(question)
    part_words = "|".join(PART_WORDS.values())
    following = rf"(?:의|에서)?\s+(?:(?:곡|노래)(?:의|에서)?\s+)?"
    following += rf"(?:{part_words}|(?:(?:가장|제일)\s+)?(?:{DIFFICULTY_WORDS}))"
    matches = []
    for song in songs:
        title = spoken_text(song["title"])
        artist = spoken_text(song["artist"])
        if not title:
            continue
        names = [spoken_text(value) for value in artist_spellings(song["artist"])]
        names = "|".join(name_pattern(name) for name in names if name)
        prefix = rf"(?:(?:{names})(?:의)?\s+)?" if names else ""
        escaped = name_pattern(title)
        title_form = rf"(?:{escaped}|\"{escaped}\"|'{escaped}'|“{escaped}”|‘{escaped}’)"
        match = re.match(prefix + title_form + following, query)
        if match:
            matches.append((len(title), song))
    if not matches:
        return []
    longest = max(length for length, _ in matches)
    return [song for length, song in matches if length == longest]


def pitches(value):
    midi = round(value)
    note = f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"
    cents = round((value - midi) * 100)
    return f"{note} ({cents:+d}센트)" if cents else note


def score_location(timeline, span):
    loc = span["start"]
    bar = timeline[loc["bar"]]
    label = bar["label"] or str(loc["bar"] + 1)
    beat = loc["q"] / bar["beat_quarters"] + 1
    return f"{label}마디 {beat:.3f}".rstrip("0").rstrip(".") + "박"


PASSAGE_TOOLS = {"get_drum_passage": "drums", "get_vocal_passage": "vocals"}


def passage_candidates(instrument, database, song, score_id, part_id, focus=None):
    # Both discovery and follow-up use the same edition and original score events.
    if instrument == "drums":
        from drum_passages import drum_candidates
        return drum_candidates(database, song, score_id, part_id, focus)
    if instrument == "vocals":
        from vocal_passages import vocal_candidates
        return vocal_candidates(database, song, score_id, part_id, focus)
    return None


def difficulty_key(part, hard):
    if part["instrument"] == "vocals":
        metrics = part["highest"], part["highest"] - part["lowest"]
    else:
        metrics = part["count"], part.get("simultaneous", 0)
    return tuple(-value for value in metrics) if hard else metrics


def find_difficulty(database, question, songs, parts, artist="", *, title_scoped=False, order=None):
    named = set()
    if order is not None and artist:
        named = {song["artist"] for song in songs if song["artist"]} or {artist}
    elif order is None and not title_scoped:
        artists = {song["artist"] for song in songs if song["artist"]}
        named = artists_in(question, artists)
        if not named and artist:
            named = {name for name in artists if artist_key(name) == artist_key(artist)} or {artist}
        if named:
            songs = [song for song in songs if song["artist"] in named]

    hard = order == "hard" if order is not None else bool(re.search(HARD_DIFFICULTY, question.casefold()))
    single_song = songs[0] if title_scoped and len(songs) == 1 else None
    song_name = f"〈{single_song['title']}〉" if single_song else ""
    song_label = " · ".join(value for value in (song_name, single_song["artist"]) if value) if single_song else ""
    mode = "score_section" if single_song else "score"
    if len(parts) != 1:
        options = parts or list(PART_WORDS)
        scope = song_label or " · ".join(sorted(named)) or (songs[0]["title"] if len(songs) == 1 else "공개 곡")
        target = " ".join(value for value in (single_song["artist"], song_name) if value) if single_song else scope
        if single_song:
            answer = f"{scope} 악보에서 어느 파트의 어려운 구간을 볼까요?" if hard else f"{scope} 악보에서 어느 파트를 볼까요?"
            follow_up = "어려운 부분" if hard else "난이도"
        else:
            answer = f"{scope}에서 어느 파트를 기준으로 추천할까요?"
            follow_up = "어려운 곡 추천" if hard else "쉬운 곡 추천"
        return {"answer": answer, "sources": [], "song_scores": [],
                "mode": mode, "insufficient": False,
                "question_options": [{"label": PART_LABELS[part], "question": f"{target} {PART_LABELS[part]} {follow_up}"}
                                     for part in options]}

    instrument = parts[0]
    by_id = {song["id"]: song for song in songs}
    choices = {}
    with database.connection() as connection:
        rows = connection.execute("""SELECT song_id, score_id, metrics, timeline FROM score_analyses
            WHERE version = ? ORDER BY score_id""", (ANALYSIS_VERSION,)).fetchall()
    for row in rows:
        if row["song_id"] not in by_id:
            continue
        for part in json.loads(row["metrics"]):
            if part["instrument"] != instrument and (instrument, part["instrument"]) != ("piano", "keyboard"):
                continue
            previous = choices.get(row["song_id"])
            if previous is None or difficulty_key(part, hard) < difficulty_key(previous[1], hard):
                choices[row["song_id"]] = row, part

    ranking = sorted(choices.values(), key=lambda item: (difficulty_key(item[1], hard), by_id[item[0]["song_id"]]["title"]))
    if not ranking:
        scope = song_label or "선택한 곡"
        return {"answer": f"{scope}에서 분석할 수 있는 {PART_LABELS[instrument]} 악보를 찾지 못했어요.", "sources": [],
                "song_scores": [], "mode": mode, "insufficient": True}

    edition, top = ranking[0]
    song = by_id[edition["song_id"]]
    if single_song and instrument in PASSAGE_TOOLS.values() and top.get("part_id"):
        passages = passage_candidates(instrument, database, song, edition["score_id"], top["part_id"])
        if passages:
            return passages
    location = score_location(unpack(edition["timeline"]), top["evidence"])
    if instrument == "vocals":
        answer = (f"보컬 악보의 최고음은 **{pitches(top['highest'])}**입니다. 이 음은 **{location}**에 나오고, "
                  f"최저음은 {pitches(top['lowest'])}이에요.")
        if not single_song:
            direction = "높은" if hard else "낮은"
            answer += f" 최고음이 {direction} 순서로 비교했어요."
    elif instrument == "drums":
        answer = (f"드럼 타격이 가장 몰리는 구간은 **{location}**에서 시작해요. 악보 템포를 반영하면 "
                  f"이 구간의 **1초 동안 {top['count']}타**가 나와요.")
        if not single_song:
            answer += " 1초에 타격이 가장 많이 몰리는 구간을 곡마다 찾아 비교했어요."
    else:
        answer = (f"{top['name']} 파트에서 음을 새로 치는 시점이 가장 몰리는 곳은 **{location}**이에요. "
                  f"그 구간에서는 **1초에 {top['count']}번** 음을 새로 치고, 곡 전체에서 한 번에 시작하는 음은 최대 {top['simultaneous']}개예요.")
        if not single_song:
            answer += " 음표 전환 속도와 동시음 수를 기준으로 비교했어요."
    answer += " [1]"
    if not single_song:
        answer += f"\n\n같은 파트의 수치를 확인할 수 있는 {len(ranking)}곡을 비교했어요."
    source = {"id": song["id"], "title": song["title"], "label": f"[1] {top['name']} 악보 · {location}",
              "clip": {"score_id": edition["score_id"], "preferred_part": top.get("part_id"), "spans": [top["evidence"]]}}
    metrics = {"instrument": instrument, "location": location}
    if not single_song:
        metrics["compared_songs"] = len(ranking)
    if instrument == "vocals":
        metrics.update(highest=pitches(top["highest"]), lowest=pitches(top["lowest"]),
                       basis="보컬 악보의 음높이. 실제 녹음의 발성이나 옥타브는 확인하지 않음")
    else:
        metrics.update(window_seconds=1, peak=top["count"],
                       unit="동시타 포함 타격 수" if instrument == "drums" else "서로 다른 음 시작 시점 수")
        if instrument == "drums":
            metrics["limitation"] = "타격 밀도가 최대인 1초다. 손발의 분리나 연속 동작은 평가하지 않아 실제로 가장 어려운 구간인지는 알 수 없다."
        if "simultaneous" in top:
            metrics["maximum_simultaneous"] = top["simultaneous"]
    return {"answer": answer, "sources": [source], "insufficient": False, "mode": mode,
            "evidence": [{"citation": "[1]", "text": answer.removesuffix(" [1]"), "data": metrics}],
            "song_scores": [by_id[row["song_id"]] for row, _ in ranking]}


def aligned_lyrics(database, song_id, phrases):
    if not phrases or not all(phrases):
        return None
    with database.connection() as connection:
        editions = connection.execute("""SELECT score_id, timeline, lyrics FROM score_analyses
            WHERE song_id = ? AND version = ? ORDER BY score_id""", (song_id, ANALYSIS_VERSION)).fetchall()
    for edition in editions:
        occurrences = lyric_occurrences(unpack(edition["lyrics"]), phrases)
        if occurrences:
            return {"clip": {"score_id": edition["score_id"], "spans": occurrences[:8]},
                    "label_suffix": "악보에서 가사 위치 확인"}
    return None


def indexed_lyric_matches(database, song_ids, phrases):
    if not phrases or not all(phrases):
        return {}, set()
    with database.connection() as connection:
        editions = connection.execute("""SELECT song_id, score_id, lyrics FROM score_analyses
            WHERE version = ? ORDER BY score_id""", (ANALYSIS_VERSION,)).fetchall()
    matched, available = {}, set()
    for edition in editions:
        song_id = edition["song_id"]
        if song_id not in song_ids or song_id in matched:
            continue
        streams = unpack(edition["lyrics"])
        if streams:
            available.add(song_id)
        occurrences = lyric_occurrences(streams, phrases)
        if occurrences:
            matched[song_id] = {"score_id": edition["score_id"], "spans": occurrences[:8]}
    return matched, available


def timed_lyric_passage(database, song_id, passage):
    lines = sorted({line for text in passage.splitlines() if len(line := lyric_key(text)) >= 6}, key=len, reverse=True)
    for line in lines:
        located = aligned_lyrics(database, song_id, [line])
        if located:
            return located
    return None
