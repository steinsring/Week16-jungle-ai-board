"""Read lyric syllables from an indexed staff. Only the score supplies timing."""
import unicodedata

from score_analysis import lyric_key


def _originals(lyrics):
    """Index optional spelling and word breaks by the same offsets as lyric_key."""
    for item in lyrics:
        text = unicodedata.normalize("NFC", item.get("text") or "")
        rendered = []
        separator = ""
        for char in text:
            if char.isspace():
                separator = " "
            elif char in "'’" and not separator:
                separator = char
            elif char.isalnum():
                rendered.append(separator + char)
                separator = ""
        key = lyric_key(text)
        if key and len(rendered) == len(key):
            yield key, rendered


def _display(text, start, end, originals):
    # Require a literal local match around the syllable. A mismatch, missing
    # verse or alternate wording can never shift the subsequent score offsets.
    left = max(0, start - 4)
    fragment = text[left:end + 4]
    for key, rendered in originals:
        index = key.find(fragment)
        if index >= 0 and (len(fragment) >= 4 or fragment == key):
            offset = index + start - left
            return "".join(rendered[offset:offset + end - start])
    return text[start:end]


def syllable_map(streams, part_id, lyrics=()):
    """Map (bar index, quarter offset) to the syllable printed at that attack.

    Leading spaces are intentional. If different verses share an onset,
    the time map cannot identify the verse, so leave that position unlabelled.
    """
    if not part_id:
        return {}
    originals = list(_originals(lyrics or ()))
    labels = {}
    for stream in streams:
        text = stream["text"]
        for start, end, loc, _ in stream["notes"]:
            if loc.get("part_id") != part_id or not 0 <= start < end <= len(text):
                continue
            pos = loc["bar"], round(loc["q"], 6)
            label = _display(text, start, end, originals)
            if pos not in labels:
                labels[pos] = label
            elif lyric_key(labels[pos]) != lyric_key(label):
                labels[pos] = ""
    return {pos: label for pos, label in labels.items() if label}


def lyric_lead(streams, lyrics):
    """Identify a unique lyric-bearing staff by the entire published lyric, not its MIDI patch."""
    texts = {lyric_key(item["text"]) for item in lyrics if item.get("text")}
    matches = {}
    for stream in streams:
        if not stream.get("text") or stream["text"] not in texts or not stream.get("notes"):
            continue
        for _, _, loc, _ in stream["notes"]:
            matches.setdefault(loc["part_id"], set()).add((loc["bar"], loc["q"]))
    if len(matches) == 1:
        return next(iter(matches.items()))
    return None, set()
