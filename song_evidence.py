"""Assign stable citations on retrieval. Only the server can create a song, source or video link."""
import json
import re
from decimal import Decimal

from song_score_search import PASSAGE_TOOLS

CITATION = re.compile(r"(?<!\\)\[(\d{1,6})\]")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
MAX_SOURCES = 8


def numbers(text):
    return {Decimal(value) for value in NUMBER.findall(text)}


def short_song(song):
    return {k: song[k] for k in ("id", "title", "artist")}


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def plain(result):
    internal = {"evidence", "tool", "summary", "part_scope", "resolved_song", "solo_focus", "details"}
    return {k: v for k, v in result.items() if k not in internal}


class EvidenceBook:
    def __init__(self):
        self.results = {}
        self.sources = {}
        self.facts = {}
        self.owners = {}
        self.solo_candidates = set()
        self.examples = {}
        self.cited_keys = set()

    def add(self, key, tool, raw):
        # Discovery results help the agent choose a passage. Only its subsequent
        # inspection supplies citations, so unselected clips cannot start playing.
        if raw.get("candidates"):
            next_tool = next(name for name, part in PASSAGE_TOOLS.items() if part == raw["part_scope"]["part"])
            self.results[key] = {"tool": tool, "sources": [], "insufficient": False,
                                 "part_scope": raw["part_scope"], "song_scores": raw["song_scores"],
                                 "next_tool": next_tool,
                                 "focuses": [focus for c in raw["candidates"] for focus in c["focus"]]}
            return {"id": key, "tool": tool, "insufficient": False, "sources": [],
                    "part_scope": raw["part_scope"], "candidates": raw["candidates"],
                    "next_tool": next_tool}
        first = len(self.sources) + 1

        def renumber(text):
            return CITATION.sub(lambda m: f"[{first + int(m[1]) - 1}]" if 1 <= int(m[1]) <= len(rows)
                                else "\\" + m[0], text)

        rows = []
        for i, source in enumerate(raw["sources"][:MAX_SOURCES], first):
            label = re.sub(r"^\[\d+\]\s*", "", source.get("label", ""))
            self.sources[i] = {**source, "label": f"[{i}] {label}".strip()}
            self.owners[i] = key
            rows.append({"citation": f"[{i}]", "song_id": source["id"], "title": source["title"], "label": label})
        for item in raw.get("evidence", [])[:MAX_SOURCES]:
            ref = CITATION.fullmatch(item.get("citation", ""))
            index = int(ref[1]) - 1 if ref else 0
            if 0 <= index < len(rows):
                rows[index]["facts"] = item.get("agent_facts") or item.get("data") or item["text"][:550]
                if item.get("examples"):
                    self.examples[first + index] = item["examples"]
        # Uncited candidates remain in the UI ranking, not in the model's evidence.
        sourced = {row["song_id"] for row in rows}
        songs = [short_song(song) for song in raw.get("song_scores", [])[:8]
                 if not sourced or song["id"] in sourced]
        summary = renumber(raw["answer"])
        result = {**raw, "tool": tool, "summary": summary}
        if raw.get("details"):
            result["details"] = {k: renumber(v) for k, v in raw["details"].items()}
        self.results[key] = result
        for i, row in enumerate(rows, first):
            # Identifiers and hidden data cannot substantiate numerical claims.
            facts = row.get("facts", CITATION.sub("", summary))
            if isinstance(facts, dict):
                if (raw.get("solo_focus") and
                        facts.get("basis") in ("accompanied_candidate", "isolated_candidate")):
                    self.solo_candidates.add(i)
                facts = {k: v for k, v in facts.items() if k != "available_parts"}
            self.facts[i] = compact([row["title"], row["label"], facts,
                                     next((s["artist"] for s in songs if s["id"] == row["song_id"]), "")])
        # Structured examples are rendered verbatim with their source, so the
        # model should not reassign part of an example to another measure.
        context = "" if any(i in self.examples for i in range(first, first + len(rows))) else summary[:1000]
        return {"id": key, "tool": tool, "summary": context, "insufficient": raw["insufficient"],
                **({"part_scope": raw["part_scope"]} if raw.get("part_scope") else {}),
                "sources": rows, "songs": songs, "choices": raw.get("question_options", [])}

    def selected(self, selection):
        requested = selection.get("use")
        keys = [k for k in requested if isinstance(k, str) and k in self.results] if isinstance(requested, list) else []
        return [self.results[k] for k in dict.fromkeys(keys)]

    def unlocated_passage(self):
        # A part overview has a playback anchor at the first note. It cannot
        # supply the location of a passage that the ensemble check did not find.
        for result in reversed(self.results.values()):
            song = result.get("resolved_song")
            if song and result["insufficient"] and all(
                    s.get("overview") and s["id"] == song for s in self.sources.values()):
                return {**plain(result), "answer_origin": "insufficient"}

    def comparison_details(self):
        # The prepared guide belongs to a single comparison, never to a
        # mixed answer that also needs evidence from other tools.
        last = next(reversed(self.results.values()), {})
        if len(set(self.owners.values())) == 1:
            return last.get("details")

    def problem(self, selection):
        answer = selection.get("answer")
        if not self.sources or self.comparison_details():
            return None
        if not isinstance(answer, str) or not answer.strip():
            return None if selection.get("use") or selection.get("clarification") else "근거와 함께 답변을 작성하세요."
        refs = [int(n) for n in CITATION.findall(answer)]
        if not refs or not set(refs).issubset(self.sources):
            return "실제 검색 결과의 citation 번호만 [1] 형식으로 붙여 주세요."
        for key, result in self.results.items():
            if result.get("comparison") and result.get("mode") != "similar_progressions":
                pair = {n for n, owner in self.owners.items() if owner == key}
                if pair.intersection(refs) and not pair.issubset(refs):
                    return "비교할 두 구간의 출처를 모두 인용하세요."
            if result.get("mode") == "similar_progressions" and not result["insufficient"]:
                pair = [n for n, owner in self.owners.items() if owner == key]
                if list(dict.fromkeys(n for n in refs if n in pair)) != pair:
                    return "코드 진행이 비슷한 추천곡을 먼저 인용하고 기준곡의 마디와 코드도 별도 출처로 인용하세요."
        if self.solo_candidates.intersection(refs) and "후보" not in answer:
            return "악보에 정확한 시작 표기가 없는 구간입니다. 해당 마디를 ‘솔로 후보’라고 명시하세요."
        if len(answer) > 3000:
            return "답변을 3000자 이내로 줄여 주세요."
        # Check numbers against the cited evidence, never against other tool calls or IDs.
        text = re.sub(r"(?m)^\s*\d+[.)]\s+", "", answer)
        available = numbers("\n".join(self.facts[i] for i in set(refs)))
        missing = numbers(CITATION.sub("", text)) - available
        if missing:
            return "인용한 근거에서 확인되지 않는 수치를 제거하거나 알맞은 출처를 인용하세요. " + ", ".join(map(str, sorted(missing)[:8]))
        return None

    def compose(self, answer, mode):
        answer = re.sub(r"\n+\s*(?=\[\d+\]\s*$)", " ", answer)
        ordered = list(dict.fromkeys(int(n) for n in CITATION.findall(answer)))
        self.cited_keys = {self.owners[i] for i in ordered}
        renumber = {old: i for i, old in enumerate(ordered, 1)}
        sources = []
        for old, new in renumber.items():
            source = self.sources[old]
            sources.append({**source, "label": re.sub(r"^\[\d+\]", f"[{new}]", source["label"])})
            if mode == "generated" and old in self.examples:
                tag = f" [{old}]" if len(ordered) > 1 else ""
                answer += "\n\n" + "\n".join(f"- {line}{tag}" for line in self.examples[old])
        # A secondary comparison must not supply the headline or replace the
        # primary song's results. Use the same citation that leads the answer.
        primary = self.results[self.owners[ordered[0]]]
        output = plain(primary)
        # A comparison can follow an introductory citation from a different tool.
        for key in dict.fromkeys(self.owners[i] for i in ordered):
            comparison = self.results[key].get("comparison")
            if comparison:
                output["comparison"] = comparison
                break
        if output.get("song_scores") and not output.get("comparison"):
            first_id = sources[0]["id"]
            output["song_scores"] = sorted(output["song_scores"], key=lambda song: song["id"] != first_id)
        output.update(answer=CITATION.sub(lambda m: f"[{renumber[int(m[1])]}]", answer),
                      sources=sources, answer_origin=mode)
        return output

    def finish(self, selection):
        details = self.comparison_details()
        if details:
            last = next(reversed(self.results.values()))
            # The model can select optional facts but cannot rewrite a
            # measured pitch, change the citation or swap the two titles.
            include = selection.get("include")
            chosen = [text for key, text in details.items() if isinstance(include, list) and key in include]
            return self.compose("\n\n".join([last["summary"], *chosen]), "comparison")
        answer = selection.get("answer")
        answer = answer.strip() if isinstance(answer, str) else ""
        requested = self.selected(selection)
        candidates = requested or list(self.results.values())
        choices = next((r for r in reversed(candidates) if r.get("question_options")), None)
        if choices and not any(r["sources"] for r in candidates):
            return {**plain(choices), "answer_origin": "clarification"}
        if self.sources and answer and not self.problem(selection):
            result = self.compose(answer, "generated")
            if choices:
                result["question_options"] = choices["question_options"]
            return result
        clarification = selection.get("clarification")
        if isinstance(clarification, str) and clarification.strip() and not requested:
            return {"answer": clarification.strip()[:350], "sources": [], "song_scores": [],
                    "mode": "song_catalog", "insufficient": True, "answer_origin": "clarification"}
        return self.fallback(selection)

    def fallback(self, selection):
        selected = self.selected(selection)
        chosen = [r for r in selected if r["sources"]] or [r for r in self.results.values() if r["sources"]]
        if chosen:
            lines = []
            for result in chosen:
                line = result["summary"]
                if not CITATION.search(line):
                    refs = [f"[{i}]" for i, key in self.owners.items() if self.results[key] is result]
                    line += " " + "".join(refs)
                lines.append(line)
            return self.compose("\n\n".join(dict.fromkeys(lines)), "evidence")
        if self.results:
            last = (selected or list(self.results.values()))[-1]
            if last["insufficient"] or last.get("question_options"):
                return {**plain(last), "answer_origin": "clarification" if last.get("question_options") else "insufficient"}
        return {"answer": "질문에 답할 곡 자료를 확인하지 못했어요.", "sources": [], "song_scores": [],
                "mode": "song_catalog", "insufficient": True, "answer_origin": "insufficient"}
