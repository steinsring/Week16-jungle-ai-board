"""Turn a song introduction into an opening post and ordered Markdown comments."""
import re


COMMENT_LIMIT = 3000
HEADING = re.compile(r"^(#{1,3})[ \t]+\S", re.M)


REFERENCE_LINK = re.compile(r"!?\[[^\]]*\]\(https?://[^)]+\)")
PRONUNCIATION = re.compile(r"^#{1,6}\s+.*(?:발음|pronunciation|phonetic|\bIPA\b)", re.I)


def clean_introduction(text):
    """Remove navigation-only rows and pronunciation supplements at import."""
    lines = []
    skip_level = None
    for line in text.splitlines():
        heading = HEADING.match(line)
        if heading:
            level = len(heading[1])
            if skip_level is not None and level <= skip_level:
                skip_level = None
            if skip_level is None and PRONUNCIATION.match(line):
                skip_level = level
                while lines and not lines[-1].strip():
                    lines.pop()
                if lines and lines[-1].strip().casefold() in ("## lyrics", "## 가사"):
                    lines.pop()
        if skip_level is not None:
            continue
        if REFERENCE_LINK.search(line) and not REFERENCE_LINK.sub("", line).strip(" \t·•|-—*"):
            continue
        # Exclude standalone directions to external practice material.
        if "참고해 옮긴" in line or "공식 MV" in line:
            sentences = re.split(r"(?<=[.!?])\s+", line)
            line = " ".join(s for s in sentences if not re.search(
                r"(?:반주|연주|타브|악보)를? 참고해 옮긴|공식 MV에 맞춰 연습", s))
        if line.strip() or (lines and lines[-1].strip()):
            lines.append(line)
    return "\n".join(lines).strip()


def _sections(text):
    headings = list(HEADING.finditer(text))
    if not headings:
        # With no headings, only the lead paragraph has a clear boundary.
        return re.split(r"\n[ \t]*\n+", text, maxsplit=1)

    # Keep part notes and pronunciation lines with their enclosing section.
    level = 2 if any(len(h[1]) <= 2 for h in headings) else 3
    starts = [h.start() for h in headings if len(h[1]) <= level]
    sections = []
    start = 0
    for stop in [*starts, len(text)]:
        block = text[start:stop].strip()
        if any(line.strip() and not HEADING.match(line) for line in block.splitlines()):
            sections.append(block)
            start = stop
    # Preserve an unfinished final heading without creating an empty comment.
    if not sections:
        return [text]
    if start < len(text):
        sections[-1] += "\n\n" + text[start:].strip()
    return sections


def _fit_comment(text):
    """Prefer balanced paragraphs and preserve line breaks."""
    while len(text) > COMMENT_LIMIT:
        count = (len(text) + COMMENT_LIMIT - 1) // COMMENT_LIMIT
        target = len(text) // count
        lower = max(1, len(text) - (count - 1) * COMMENT_LIMIT)
        for boundary in (r"\n[ \t]*\n+", r"\n", r"[ \t]+"):
            cuts = [m.start() for m in re.finditer(boundary, text)
                    if lower <= m.start() <= COMMENT_LIMIT]
            if cuts:
                target = min(cuts, key=lambda i: abs(i - target))
                break
        yield text[:target].rstrip()
        text = text[target:].lstrip()
    if text:
        yield text


def split_introduction(description: str, summary: str) -> tuple[str, list[str]]:
    """Split cleaned prose without repeating a summary already in the text."""
    description = clean_introduction(description)
    lead, *sections = _sections(description)
    summary = clean_introduction(summary)
    if summary and " ".join(summary.split()) not in " ".join(description.split()):
        lead = (summary + "\n\n" + lead).strip()
    return lead, [comment for section in sections for comment in _fit_comment(section)]
