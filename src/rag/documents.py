"""Only public, human-authored thread fields are searchable."""

import re

# Estimate one token per Hangul syllable, punctuation or four ASCII characters.
_TOKEN = re.compile(r"[a-zA-Z0-9_]{1,4}|\S")
SIZE = 500
OVERLAP = 100


def split(text):
    tokens = list(_TOKEN.finditer(text))
    for start in range(0, len(tokens), SIZE - OVERLAP):
        end = min(start + SIZE, len(tokens))
        yield text[tokens[start].start() : tokens[end - 1].end()]
        if end == len(tokens):
            break


def chunks(post):
    fields = [post["title"], post["body"]]
    if post["tags"]:
        fields.append(" ".join(f"#{tag}" for tag in post["tags"]))
    fields.extend(f"댓글: {comment['body']}" for comment in post["comments"])
    return list(split("\n".join(fields)))
