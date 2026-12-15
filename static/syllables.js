// Fix the time scale once per track. A label may extend past a short note,
// so reserve space between neighboring label centers, not inside each note.
function syllableSpacing(events) {
    let previous, spacing = Infinity;
    for (const [start, end, , , word] of events) {
        if (!word || end <= start || start === previous?.start) continue;
        const center = (start + end) / 2;
        const width = Array.from(word.trim()).reduce((w, c) => w + (c.charCodeAt(0) < 128 ? 8 : 14), 3);
        if (previous && center > previous.center) {
            const minDistance = (width + previous.width) / 2;
            spacing = Math.min(spacing, (center - previous.center) / minDistance);
        }
        previous = {start, center, width};
    }
    return previous && spacing;
}

function attachSyllable(mark, word) {
    const label = appendText(mark, "span", word.trim(), "note-syllable");
    mark.title += " · " + label.textContent;
}
