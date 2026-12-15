import os
import re
import unicodedata

from score_analysis import ANALYSIS_VERSION, unpack
from score_phrases import fetch_score_marks, fetch_vocal_refrains, named_section, position
from song_score_search import score_location


SECTION_NAMES = {"intro": "인트로", "chorus": "코러스", "highlight": "하이라이트"}
SECTION_WORDS = r"인트로|전주|도입부|후렴구?|코러스|훅|하이라이트|클라이맥스|\b(?:intro(?:duction)?|chorus|hook|highlight|climax)\b"
QUOTED = re.compile(r"""〈[^〉]*〉|「[^」]*」|『[^』]*』|《[^》]*》|"[^"]*"|'[^']*'|“[^”]*”|‘[^’]*’""")
ADJACENT_CHORUS = re.compile(r"\b(?:pre|post)[\s-]*chorus\b|(?:프리|포스트)[\s-]*(?:코러스|후렴(?:구)?)")
SCORE_READ_ERRORS = (OSError, RuntimeError, ValueError, TypeError, KeyError, EOFError)


def section_request(question):
    query = unicodedata.normalize("NFKC", question).strip().casefold()
    if re.search(r"가사|노랫말", query) and re.search(r"들어가|들어간|들어\s*있|포함|나오|나온|나와|등장|명시|그대로", query):
        return None
    unquoted = ADJACENT_CHORUS.sub(" ", QUOTED.sub(" ", query))
    # The offline search uses the same section names as the score reader.
    match = re.search(SECTION_WORDS, unquoted)
    return named_section(match[0]) if match else None


def section_candidates(marks, section):
    ordered = sorted(marks, key=lambda mark: position(mark["loc"]))
    matches = [mark for mark in ordered if named_section(mark["label"]) == section]
    if section == "highlight" and not matches:
        return [mark for mark in ordered if named_section(mark["label"]) == "chorus"]
    return matches


def score_section_answer(answer, sources=(), *, songs=(), options=()):
    return {"answer": answer, "sources": list(sources), "song_scores": list(songs), "mode": "score_section",
            "insufficient": not (sources or options), **({"question_options": list(options)} if options else {})}


def repeated_section_answer(song, edition, timeline, repeats, section):
    spans = [{"start": mark["loc"]} for mark in repeats]
    locations = [score_location(timeline, span) for span in spans]
    reason = f"가사·음높이·박자가 일치하는 보컬 음표 {repeats[0]['matched_notes']}개가 반복돼요."
    if section == "highlight":
        answer = f"{reason} 첫 반복 구절인 **{locations[0]}**을 하이라이트 후보로 골랐어요. [1]"
    else:
        answer = f"{reason} **{'과 '.join(locations)}**에서 같은 구절이 시작해 후렴 후보로 봤어요. [1]"
    source = {"id": song["id"], "title": song["title"], "label": f"[1] 악보의 반복 보컬 구절 · {locations[0]}",
              "clip": {"score_id": edition["score_id"], "spans": spans[:1]}}
    return score_section_answer(answer, [source], songs=[song])


def find_score_section(database, question, songs, section):
    term = SECTION_NAMES[section]
    if not songs:
        return score_section_answer(f"{term}를 확인할 곡을 찾지 못했어요. 곡 제목을 같이 알려 주세요.")
    if len(songs) > 1:
        options = [{"label": f"{song['title']} · {song['artist']}", "question": f"{song['artist']} 〈{song['title']}〉 {term}"}
                   for song in songs[:5]]
        return score_section_answer(f"어느 곡의 {term}를 찾을까요?", options=options)

    song = songs[0]
    with database.connection() as connection:
        editions = connection.execute(
            """SELECT m.score_id, m.model_sha, a.timeline
            FROM score_models AS m JOIN score_analyses AS a USING (song_id, score_id)
            WHERE m.song_id = ? AND a.version = ? ORDER BY m.score_id""",
            (song["id"], ANALYSIS_VERSION),
        ).fetchall()
    if not editions:
        return score_section_answer(f"〈{song['title']}〉에서 {term} 위치를 확인할 공개 악보가 없어요.")

    base = os.environ.get("SONG_SOURCE_BASE_URL", "").strip()
    if not base and section != "intro":
        return score_section_answer("공개 악보 API 주소가 설정되면 구간 표기를 확인할 수 있어요.")
    checked = False
    selected = None
    for edition in editions:
        timeline = unpack(edition["timeline"])
        # The first notated beat is a valid listening anchor, even without a named section.
        if section == "intro" and selected is None and timeline and timeline[0]["quarters"] > 0:
            selected = edition, timeline, [{"label": None, "loc": {"bar": 0, "q": 0}}]
        if not base:
            continue
        try:
            marks, _ = fetch_score_marks(base, song["id"], edition["score_id"], edition["model_sha"])
        except SCORE_READ_ERRORS:
            continue
        checked = True
        candidates = section_candidates(
            [mark for mark in marks if 0 <= mark["loc"]["bar"] < len(timeline)
             and 0 <= mark["loc"]["q"] < timeline[mark["loc"]["bar"]]["quarters"]], section,
        )
        if candidates:
            explicit = named_section(candidates[0]["label"]) == section
            if selected is None or explicit:
                selected = edition, timeline, candidates
            if explicit:
                break

    if selected:
        edition, timeline, candidates = selected
        mark = candidates[0]
        span = {"start": mark["loc"]}
        location = score_location(timeline, span)
        label = mark["label"]
        if section == "intro":
            answer = (f"인트로는 **{location}**에서 시작해요. [1]" if label
                      else f"곡의 도입부는 악보가 시작하는 **{location}**부터 들을 수 있어요. [1]")
        elif section == "highlight":
            if named_section(label) == "highlight":
                reason = "악보의 하이라이트 표기를 확인했어요."
            else:
                reason = "악보에서 첫 후렴으로 표시된 구간을 하이라이트로 골랐어요."
            answer = f"{reason} **{location}**에서 시작해요. [1]"
        else:
            answer = f"첫 코러스는 **{location}**에서 시작해요. [1]"
            others = [f"{mark['label']} ({score_location(timeline, {'start': mark['loc']})})" for mark in candidates[1:]]
            if others:
                answer += "\n\n같은 악보에 " + ", ".join(others) + "도 표시되어 있어요."
        basis = f"악보 구간 표기 · {label}" if label else "악보 시작"
        source = {"id": song["id"], "title": song["title"], "label": f"[1] {basis} · {location}",
                  "clip": {"score_id": edition["score_id"], "spans": [span]}}
        return score_section_answer(answer, [source], songs=[song])

    if section == "intro":
        return score_section_answer(f"〈{song['title']}〉 악보에서 시작 위치를 확인할 수 없어요.")
    if checked:
        for edition in editions:
            try:
                repeats = fetch_vocal_refrains(base, song["id"], edition["score_id"], edition["model_sha"])
            except SCORE_READ_ERRORS:
                continue
            if repeats:
                return repeated_section_answer(song, edition, unpack(edition["timeline"]), repeats, section)
        mark = "하이라이트나 후렴" if section == "highlight" else "코러스"
        return score_section_answer(f"〈{song['title']}〉 공개 악보에서 {mark} 표기나 구간을 뒷받침할 반복을 찾지 못했어요.")
    return score_section_answer(f"〈{song['title']}〉 공개 악보를 지금 조회할 수 없어요.")
