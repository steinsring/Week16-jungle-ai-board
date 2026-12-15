import math
from dataclasses import dataclass


PITCH_CLASSES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def number(value, default=0):
    return value if type(value) in (int, float) and math.isfinite(value) else default


def midi_pitch(pitch):
    if not isinstance(pitch, dict) or pitch.get("step") not in PITCH_CLASSES:
        return None
    octave = number(pitch.get("octave"), None)
    if octave is None:
        return None
    return 12 * (octave + 1) + PITCH_CLASSES[pitch["step"]] + number(pitch.get("alter"))


def part_metadata(model, reference):
    metadata = {part["id"]: part for part in reference["parts"]}
    metadata.update({part["id"]: {**metadata.get(part["id"], {}), **part}
                     for part in model.get("partList") or []})
    return metadata


def tablature_staves(part):
    """Return one-based staff numbers, independent of pitch, tuning and voice."""
    staves = part.get("staves")
    if not isinstance(staves, list):
        return []
    return [i for i, staff in enumerate(staves, 1) if isinstance(staff, dict)
            and ((staff.get("clef") or {}).get("sign") == "TAB" or staff.get("type") in ("tab", "tablature"))]


def bar_label(measure, index):
    label = measure.get("displayNumber")
    return str(label if label is not None else measure.get("number", index + 1))


def meter_beats(value, default):
    if isinstance(value, str):
        groups = value.split("+")
        if all(group.strip().isdecimal() for group in groups):
            value = sum(int(group) for group in groups)
    value = number(value, default)
    return value if value > 0 else default


@dataclass
class MeasureClock:
    divisions: float = 1
    beats: float = 4
    beat_type: float = 4
    free_meter: bool = False

    def apply(self, attributes):
        divisions = number(attributes.get("divisions"))
        if divisions > 0:
            self.divisions = divisions
        time = attributes.get("time")
        if isinstance(time, dict):
            self.beats = meter_beats(time.get("beats"), self.beats)
            beat_type = number(time.get("beatType"))
            if beat_type > 0:
                self.beat_type = beat_type
            self.free_meter = bool(time.get("senzaMisura"))

    def duration(self, measure, events):
        validation = measure.get("validation") or {}
        if self.free_meter or validation.get("isPickup"):
            actual = number(validation.get("actualDuration"))
            if actual <= 0:
                actual = max((number(event.get("offset")) + number(event.get("duration")) for event in events), default=0)
            if actual > 0:
                return actual
        return self.divisions * self.beats * 4 / self.beat_type
