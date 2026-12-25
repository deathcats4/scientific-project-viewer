"""Recognize explicit measurement changes within already matched text blocks."""

from collections import Counter
from dataclasses import dataclass
import re


_MAX_BLOCK_LENGTH = 4000
_MAX_MEASUREMENTS = 40
_MAX_CHANGES = 8
_SPACE = r"[^\S\r\n]*"
_SIGN = r"[+−-]?"
_INTEGER = r"(?:[0-9]{1,3}(?:[ \u00a0\u2009\u202f][0-9]{3})+|[0-9]+)"
_DECIMAL = rf"(?:{_INTEGER}(?:\.[0-9]+)?|\.[0-9]+)"
_NUMBER = rf"{_SIGN}{_DECIMAL}(?:[eE]{_SIGN}[0-9]+)?"
_VALUE = rf"{_NUMBER}(?:{_SPACE}(?:±|\+/-){_SPACE}{_NUMBER})?"
_UNIT = (
    rf"(?:(?:wt|vol|mol|at)\.?{_SPACE}\\?%|\\?%|‰|ppm|ppb|ppt|"
    rf"(?:mL|μL|µL|L){_SPACE}/{_SPACE}(?:min|s|h)|"
    rf"(?:km|cm|mm|m){_SPACE}/{_SPACE}(?:s|min|h)|"
    rf"(?:kg|mg|g){_SPACE}/{_SPACE}(?:cm|m)(?:³|3)|"
    rf"(?:mol|mmol|μmol|µmol){_SPACE}/{_SPACE}(?:mL|L)|"
    rf"(?:kW|W){_SPACE}/{_SPACE}m(?:²|2)|"
    rf"(?:kJ|J){_SPACE}/{_SPACE}(?:kg|g)|"
    rf"(?:MPa|kPa){_SPACE}/{_SPACE}m|"
    rf"(?:μg|µg|mg|kg|g){_SPACE}/{_SPACE}(?:kg|g|mL|L|t)|"
    rf"°{_SPACE}[CF]|℃|℉|K|MPa|GPa|kPa|Pa|Ma|Ga|ka|mD|μD|µD|nD|"
    r"μm|µm|nm|mm|cm|km|m|μg|µg|mg|kg|g|mL|L|h|"
    r"纳米|微米|毫米|厘米|米|千米|摄氏度)"
)
_START = r"(?<![a-zA-Z0-9_./+−^\-])(?<![0-9],)"
_END = r"(?![a-zA-Z0-9_µμ/⁰¹²³⁴⁵⁶⁷⁸⁹^]|[-−][0-9])"
_MEASUREMENT = re.compile(rf"{_START}{_VALUE}{_SPACE}{_UNIT}{_END}")
_FIRST_ENDPOINT = rf"{_NUMBER}{_SPACE}(?:{_UNIT}{_END}{_SPACE})?"
_COMPOUND = re.compile(
    rf"(?:{_START}{_FIRST_ENDPOINT}(?:[-−–—~～×*]|(?i:\bto\b)|至|到){_SPACE}"
    rf"|(?i:\bbetween\b){_SPACE}{_FIRST_ENDPOINT}(?i:\band\b){_SPACE})"
    rf"{_NUMBER}{_SPACE}{_UNIT}{_END}"
)
_LITERAL = re.compile(
    r"(`+)[^\r\n]*?\1|\$[^$\r\n]+\$|"
    r"\\(?:cite[a-zA-Z]*|eqref|ref|label)(?:\[[^\]\r\n]*\])*\{[^{}\r\n]*\}"
)
_REFERENCE = re.compile(
    rf"(?:\b(?:fig(?:ure)?s?|tab(?:le)?s?)\.?|附?[图表]){_SPACE}S?[0-9]+(?:[a-z](?![a-z0-9]))?"
    rf"(?:{_SPACE}(?:[,、–-]|\band\b|和){_SPACE}S?[0-9]+[a-z](?![a-z0-9]))*",
    re.IGNORECASE,
)
_SENTENCE_BREAK = re.compile(r"[!?;。！？；\r\n]|\.(?![a-zA-Z0-9])")
_COMMA = re.compile(r"[,，]")
_WORD = re.compile(r"[a-zA-Z0-9_]+|[\u3400-\u9fff]")
_FUNCTION_WORDS = frozenset(
    "a an and are at be been by for from has have in is of on or the to was were with".split()
)
_COPYEDIT_WORDS = _FUNCTION_WORDS | {"average", "mean"}
_SAMPLE_LABELS = frozenset({"sample", "specimen", "spot", "site", "well", "borehole"})
_LABELED_SAMPLE = re.compile(
    rf"\b(?:{'|'.join(sorted(_SAMPLE_LABELS))})s?[^\S\r\n]+([a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _Measurement:
    text: str
    left: tuple[str, ...]
    right: tuple[str, ...]
    samples: tuple[str, ...]

    @property
    def context(self) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
        return self.left, self.right, self.samples


def _blank(match: re.Match[str]) -> str:
    return " " * len(match[0])


def _measurements(text: str) -> list[_Measurement]:
    searchable = _REFERENCE.sub(_blank, _LITERAL.sub(_blank, text))
    compounds = [match.span() for match in _COMPOUND.finditer(searchable)]
    matches = [
        match for match in _MEASUREMENT.finditer(searchable)
        if not any(start < match.end() and end > match.start() for start, end in compounds)
    ]
    if len(matches) > _MAX_MEASUREMENTS:
        return []
    measurements = []
    for index, match in enumerate(matches):
        m_start, m_end = match.start(), match.end()
        left_bounds = [m.end() for m in matches[:index]] + [end for _, end in compounds if end <= m_start]
        right_bounds = [m.start() for m in matches[index + 1:]] + [start for start, _ in compounds if start >= m_end]
        previous_end = max(left_bounds) if left_bounds else 0
        next_start = min(right_bounds) if right_bounds else len(text)
        left_sentence = _SENTENCE_BREAK.split(searchable[previous_end:match.start()])[-1]
        right_sentence = _SENTENCE_BREAK.split(searchable[match.end():next_start])[0]
        left = _COMMA.split(left_sentence)[-1]
        right = _COMMA.split(right_sentence)[0]
        # Keep explicit sample names when a comma separates them from the measurement.
        before_clause = left_sentence[:len(left_sentence) - len(left)]
        after_clause = right_sentence[len(right):]
        samples = tuple(_LABELED_SAMPLE.findall(f"{before_clause} {after_clause}".lower()))
        display = " ".join(text[match.start():match.end()].replace(r"\%", "%").split())
        measurements.append(_Measurement(display, tuple(_WORD.findall(left.lower())),
                                         tuple(_WORD.findall(right.lower())), samples))
    return measurements


def _copyedited_context(old: _Measurement, new: _Measurement) -> bool:
    """Allow light prose edits if one side matches and both retain their wording anchors."""
    if old.samples != new.samples:
        return False
    for stable_side, edited_side in ((0, 1), (1, 0)):
        stable = old.context[stable_side]
        if len(stable) < 2 or stable != new.context[stable_side]:
            continue
        before, after = old.context[edited_side], new.context[edited_side]
        # A sample identifier or nearby literal may be the reason the values differ.
        if _identifiers(before) != _identifiers(after):
            continue
        before_content = [word for word in before if word not in _COPYEDIT_WORDS]
        after_content = [word for word in after if word not in _COPYEDIT_WORDS]
        if not before_content or not after_content:
            continue
        near = -1 if edited_side == 0 else 0
        if before_content[near] != after_content[near]:
            continue
        shorter, longer = sorted((before_content, after_content), key=len)
        # Shared wording must stay in order. A different subject can change the meaning.
        remaining = iter(longer)
        if all(word in remaining for word in shorter):
            return True
    return False


def _identifiers(words: tuple[str, ...]) -> list[str]:
    return [
        word for index, word in enumerate(words)
        if (any(char.isdigit() for char in word) or (len(word) == 1 and word.isascii())
            or (index > 0 and words[index - 1] in _SAMPLE_LABELS and word not in _FUNCTION_WORDS))
    ]


def _normalized(value: str) -> str:
    return (
        "".join(value.split())
        .replace("−", "-")
        .replace("μ", "µ")
        .replace("℃", "°C")
        .replace("℉", "°F")
        .replace("+/-", "±")
    )


def find_measurement_changes(before: str, after: str) -> list[dict[str, str]]:
    """Return changed measurements that can be paired by their surrounding words."""
    if before == after or max(len(before), len(after)) > _MAX_BLOCK_LENGTH:
        return []
    old, new = _measurements(before), _measurements(after)
    if not old or not new:
        return []
    old_counts = Counter(item.context for item in old)
    new_counts = Counter(item.context for item in new)
    old_by_context = {item.context: item for item in old if old_counts[item.context] == 1}
    changes = []
    for item in new:
        base = old_by_context.get(item.context) if new_counts[item.context] == 1 else None
        if base is None and len(old) == len(new) == 1 and _copyedited_context(old[0], item):
            base = old[0]
        if base is None:
            continue
        if not any(item.context) and (len(old) != 1 or len(new) != 1):
            continue
        if _normalized(base.text) != _normalized(item.text):
            changes.append({"before": base.text, "after": item.text})
            if len(changes) == _MAX_CHANGES:
                break
    return changes
