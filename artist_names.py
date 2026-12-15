"""Artist search names shared by chat, score tools and the board."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

BASE = Path(__file__).with_name("artist_aliases.json")
CACHE = BASE.with_name(".artist-index.json")
EXTRA = {
    "DAY6": ["데이6"], "i-dle": ["G-IDLE"], "wave to earth": ["웨투어"],
    "쏜애플": ["Thornapple"], "윤하": ["Younha"], "페퍼톤스": ["Peppertones"],
    "FTISLAND": ["에프티아일랜드", "FT아일랜드"], "EXO": ["엑소"],
}


def normalized_name(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def public_updates(rows):
    if not isinstance(rows, list) or len(rows) > 10000:
        raise ValueError("아티스트 목록 형식을 확인해 주세요.")
    updates = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("type") not in (None, "artist"):
            continue
        if (row.get("private") or row.get("isTest") or row.get("isPublic") is False
                or row.get("visibility") not in (None, "public")
                or row.get("status") in ("private", "draft", "unpublished", "unlisted")):
            continue
        slug, name, aliases = (row.get(k) for k in ("slug", "name", "searchAliases"))
        if not all(isinstance(s, str) and s.strip() and len(s) <= 180 for s in (slug, name)):
            continue
        if not isinstance(aliases, list) or len(aliases) > 100:
            continue
        if all(isinstance(a, str) and len(a) <= 180 and a.isprintable() and normalized_name(a) for a in aliases):
            updates[slug] = {"name": name.strip().strip("\u200b"), "searchAliases": aliases}
    return updates


def sync_aliases(url):
    with urlopen(url, timeout=8) as response:
        payload = json.loads(response.read(16 * 1024 * 1024))
    updates = public_updates(payload.get("artists") if isinstance(payload, dict) else None)
    # A partial index without alias fields must not erase a previous sync.
    if updates:
        merged = {**read_cache(), **updates}
        with NamedTemporaryFile("w", dir=CACHE.parent, delete=False, encoding="utf8") as f:
            json.dump(merged, f, ensure_ascii=False)
        Path(f.name).replace(CACHE)
    return len(updates)


def read_cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def build_directory(base, updates):
    rows = {row["slug"]: row for row in base}
    for slug, update in updates.items():
        name = rows.get(slug, update)["name"]
        rows[slug] = {**update, "name": name}
    spellings = {row["name"]: row["searchAliases"] for row in rows.values()}
    for name, extra in EXTRA.items():
        spellings[name] = [*spellings.get(name, []), *extra]
    owners = {}
    for name, values in spellings.items():
        for alias in [name, *values]:
            owners.setdefault(normalized_name(alias), set()).add(name)
    spellings = {name: tuple(a for a in values if len(owners[normalized_name(a)]) == 1)
                 for name, values in spellings.items()}
    reverse = {normalized_name(a): name for name, values in spellings.items() for a in values}
    return spellings, reverse


@lru_cache(maxsize=1)
def _directory(revision):
    return build_directory(json.loads(BASE.read_text(encoding="utf8")), read_cache())


def directory():
    try:
        revision = CACHE.stat().st_mtime_ns
    except OSError:
        revision = None
    return _directory(revision)


def alias_owner(text):
    key = normalized_name(text)
    aliases = directory()[1]
    return aliases.get(key) or (aliases.get(key[:-1]) if key.endswith(("씨", "님")) else None)


def artist_key(text):
    return normalized_name(alias_owner(text) or text)


def artist_spellings(artist):
    return (artist, *directory()[0].get(artist, ()))


def compact(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def artists_in(question, artists):
    spellings, _ = directory()
    names = {compact(alias): artist for artist in sorted(artists)
             for alias in (artist, *spellings.get(artist, ())) if alias}
    if not names:
        return set()
    choices = "|".join(" ?".join(map(re.escape, key)) for key in sorted(names, key=len, reverse=True))
    query = " ".join(unicodedata.normalize("NFKC", question).casefold().split())
    pattern = rf"(?<!\w)({choices})(?: ?(?:씨|님))?(?:의|에서|은|는|이|가|을|를|와|과|이랑|랑|하고|중|노래|곡)?(?!\w)"
    return {names[m[1].replace(" ", "")] for m in re.finditer(pattern, query)}


def matches_song(needle, song, index, aliases=()):
    spellings, reverse = index
    title = normalized_name(song["title"])
    artist = normalized_name(song["artist"])
    if needle in reverse:
        return normalized_name(reverse[needle]) == artist or needle == title
    if needle in title + artist or needle in artist + title:
        return True
    other_titles = {normalized_name(alias) for alias in aliases}
    if needle in other_titles:
        return True
    for alias in (song["artist"], *spellings.get(song["artist"], ())):
        key = normalized_name(alias)
        if not key:
            continue
        if needle.startswith(key):
            rest = needle[len(key):]
            if rest in title or rest in other_titles:
                return True
            # Strip honorifics only at the boundary of a confirmed artist name.
            rest = re.sub(r"^(?:씨|님)?의?", "", rest)
            if rest == title or rest in other_titles or not rest:
                return True
        if needle.endswith(key):
            rest = needle[:-len(key)]
            if rest in title or rest in other_titles:
                return True
    return False
