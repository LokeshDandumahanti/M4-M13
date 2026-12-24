"""Find the numbers, units, standards and part codes in a sentence, so that two sentences can be compared."""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal
from typing import NamedTuple

SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
UNITS = {
    "kN/mm": "kN/mm", "N/mm": "N/mm", "kN·m": "kN·m", "N·m": "N·m", "N m": "N·m", "Nm": "N·m", "MPa": "MPa", "GPa": "GPa",
    "kPa": "kPa", "daN": "daN", "kN": "kN", "N": "N", "μm": "μm", "um": "μm", "mm": "mm", "cm": "cm", "m": "m", "kg": "kg",
    "g": "g", "kHz": "kHz", "Hz": "Hz", "°C": "°C", "degrees C": "°C", "degrees": "°", "degree": "°", "°": "°",
    "percent": "%", "per cent": "%", "%": "%", "milliseconds": "ms", "ms": "ms", "minutes": "min", "min": "min",
    "seconds": "s", "s": "s", "hours": "h", "h": "h", "cycles": "cycles", "cycle": "cycles", "years": "years", "t": "t", "J": "J",
}
UNIT = "|".join(re.escape(name) for name in sorted(UNITS, key=len, reverse=True))
NUMBER = re.compile(
    r"(?<![A-Za-z0-9_.^])(?P<sign>±\s*|(?:(?<=[\s(\[/,;:→])|(?<=^))-)?"
    r"(?P<value>\d{1,3}(?:,\d{3})+(?![\d,])|\d+(?:\.\d+)?)(?P<kilo>k(?![A-Za-z]))?(?:\s*×\s*10\^(?P<power>-?\d+))?"
    rf"(?:\s*-?\s*(?P<unit>{UNIT})(?![A-Za-z]))?")
JOINS = re.compile(r"\s*(?:-|to|and|or|×|/|→|->|,)?\s*$")
STANDARD = re.compile(
    r"\b(?P<body>UN\s?R|ISO|AIS|ASTM|DIN|EN|SAE|VDI|JIS|IEC|BS|FMVSS|ECE|IATF|IS)(?![A-Za-z])"
    r"(?:[\s-]*(?P<number>(?:[A-Z]{1,2}[\s-]?)?\d+(?:[.-]\d+)*))?")
CODE = re.compile(r"\b(?:[A-Za-z]+\d[\w.]*\w|[A-Za-z]+\d|[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*-\d+(?:-[A-Za-z0-9]+)*)\b")

SMALL = {word: value for value, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen".split())}
SMALL.update({word: 10 * value for value, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)})
SCALE = {"hundred": 100, "thousand": 1000, "million": 1_000_000}
WHOLE = {"twice": "2", "half": "0.5", "dozen": "12"}
WORDS = re.compile(rf"\b(?:{'|'.join([*SMALL, *SCALE])})(?:(?:\s+and\s+|[\s-]+)(?:{'|'.join([*SMALL, *SCALE])}))*\b", re.I)
COUNTED = re.compile(rf"\s*-?\s*(?:(?:{UNIT})(?![A-Za-z])|samples?\b|specimens?\b|parts?\b|pieces?\b)")


class Quantity(NamedTuple):
    value: Decimal
    unit: str | None
    plus_minus: bool

    def __str__(self) -> str:
        return f"{'±' if self.plus_minus else ''}{self.value.normalize():f}{' ' + self.unit if self.unit else ''}"


def normalise(text: str) -> str:
    """Give the different characters for one sign the same form. Words and figures are not touched."""
    text = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+", lambda m: "^" + m[0].translate(SUPERSCRIPT), text)
    text = unicodedata.normalize("NFKC", text)
    for old, new in (("[‐‑‒–—―−]", "-"), ("[‘’‚′]", "'"), ("[“”„″]", '"'), ("≥", ">="), ("≤", "<="),
                     (r"\+\s?/\s?-|\+-", "±"), ("[⌀ø]", "Ø"), ("[⋅∙•]", "·"), (r"(?<=\d)\s*[xX×]\s*(?=\d)", " × "),
                     (r"\bminus\s+(?=\d)", "-"), (r"\s+", " ")):
        text = re.sub(old, new, text)
    return text.strip()


def _words_to_figures(text: str) -> str:
    def value(match: re.Match) -> str:
        words = [word for word in re.split(r"[\s-]+", match[0].lower()) if word != "and"]
        if words == ["one"] and not COUNTED.match(match.string, match.end()):
            return match[0]              # "one" is usually not a quantity
        total = part = 0
        for word in words:
            if word in SMALL:
                part += SMALL[word]
            elif word == "hundred":
                part = max(part, 1) * 100
            else:
                total, part = total + max(part, 1) * SCALE[word], 0
        return str(total + part)

    for word, figure in WHOLE.items():
        text = re.sub(rf"\b{word}\b", figure, text, flags=re.I)
    return WORDS.sub(value, text)


def standards(text: str) -> dict[str, str]:
    """Named standards, as compact keys with the words used. "IS" counts only with a number after it."""
    found = {}
    for match in STANDARD.finditer(normalise(text)):
        if match["number"] or match["body"] != "IS":
            found[re.sub(r"[\s-]", "", match[0])] = match[0].strip()
    return found


def codes(text: str) -> set[str]:
    """Tokens that mix letters and figures, such as a thread size, a load case or a requirement ID."""
    return set(CODE.findall(STANDARD.sub(" ", normalise(text))))


def quantities(text: str) -> list[Quantity]:
    """Numbers with their units, including numbers written as words. Codes and standards are left out."""
    text = CODE.sub(lambda m: "_" * len(m[0]), STANDARD.sub(lambda m: " _ " if m["number"] else m[0], normalise(text)))
    text = _words_to_figures(text)
    matches = list(NUMBER.finditer(text))
    units = [UNITS.get(match["unit"]) if match["unit"] else None for match in matches]
    for i in range(len(matches) - 2, -1, -1):        # in "2.0-3.2 mm" and "50 ± 5 N·m" both numbers have the unit
        if units[i] is None and JOINS.fullmatch(text[matches[i].end():matches[i + 1].start()]):
            units[i] = units[i + 1]
    result = []
    for match, unit in zip(matches, units):
        value = Decimal(match["value"].replace(",", "")) * Decimal(10) ** (int(match["power"] or 0) + (3 if match["kilo"] else 0))
        sign = (match["sign"] or "").strip()
        result.append(Quantity(-value if sign == "-" else value, unit, sign == "±"))
    return result


def supported(quantity: Quantity, source: list[Quantity]) -> bool:
    """Whether the source states this number. A number without a unit matches any unit; ± must be stated."""
    return any(item.value == quantity.value and (quantity.unit is None or item.unit == quantity.unit)
               and (item.plus_minus or not quantity.plus_minus) for item in source)
