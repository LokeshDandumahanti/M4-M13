"""Rules that every drafted line must pass. They catch invention. They cannot tell whether a real quote proves the claim."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal, NamedTuple

from modules.agents.draft import Claim, DfmeaLine, Line, NoFailureMode, TestLine, claims
from modules.agents.sources import SourceBook
from modules.agents.text_facts import codes, normalise, quantities, standards, supported

Label = Literal["Sourced", "Assumption", "Needs fixing"]
MIN_QUOTE_WORDS = 3

# Words that name a feature or joint. The part must have it, even if a quoted sentence mentions it.
FEATURE_WORDS = {
    "weld": re.compile(r"\b(?:fillet welds?|weld(?:ed)? (?:seams?|beads?|toes?|ends?|lines?|roots?)|seam welds?|undercut)\b", re.I),
    "weld_nut": re.compile(r"\bweld(?:ed)?[ -]nuts?\b", re.I),
    "pressed": re.compile(r"\b(?:emboss(?:es|ed|ment)?|(?:pressed|stiffening) (?:ribs?|beads?))\b", re.I),
    "slot": re.compile(r"\bslots?\b", re.I),
    "relief": re.compile(r"\b(?:bend )?relief (?:notch(?:es)?|cuts?|slots?)\b", re.I),
    "bend": re.compile(r"\b(?:bends?|bend radius|bend line)\b", re.I),
}
# Joining methods and materials outside this family. The quoted words must mention them.
FOREIGN = re.compile(r"\b(?:rivets?|riveted|adhesives?|glued?|rubber|bushings?|castings?|composites?|plastics?|aluminium|aluminum)\b", re.I)
RATING = re.compile(
    r"\b(?:severity|occurrence|detection)\s*(?:ratings?|ranks?|ranking|scores?|numbers?|=|:|of|is)?\s*\d"
    r"|\b(?:severity|occurrence|detection) (?:ratings?|ranks?|ranking|scores?)\b"
    r"|\bRPN\b|\baction priority\b|\b[SOD]\s*[=:]\s*\d"
    r"|\b(?:very )?(?:high|medium|moderate|low|negligible|acceptable) (?:risk|priority|severity|occurrence|probability|likelihood)\b", re.I)
RESULT = re.compile(
    r"\b(?:has|have|had) (?:been )?(?:passed|failed|verified|validated|proven|confirmed|met)\b"
    r"|\b(?:was|were|is|are) (?:verified|validated|proven|adequate|sufficient|acceptable|compliant|safe)\b"
    r"|\b(?:passes|passed|meets|satisfies|complies with)\b"
    r"|\b(?:tests?|analysis|analyses|FEA|CAE|simulations?|solver|results?) (?:shows?|showed|confirms?|confirmed|proves?|proved)\b"
    r"|\b(?:safety factor|factor of safety|margin) (?:of|is|=)", re.I)


class Finding(NamedTuple):
    """``error`` blocks approval. ``assumption`` marks the line. ``note`` only informs."""
    check: str
    where: str
    message: str
    level: Literal["error", "assumption", "note"] = "error"


def quote_is_exact(quote: str, source: str) -> bool:
    """Whether the quote is in the source word for word, and does not cut a word or number in two."""
    quote, source = normalise(quote), normalise(source)
    start = source.find(quote) if quote else -1
    while start >= 0:
        end = start + len(quote)
        before, after = source[:start][-1:], source[end:end + 2]
        cut_start = bool(re.match(r"\w", quote)) and bool(re.match(r"[\w.,-]", before)) and not (
            before in ".,-" and not re.match(r"\d", quote))
        cut_end = bool(re.search(r"\w$", quote)) and bool(re.match(r"\w|[.,]\d", after))
        if not cut_start and not cut_end:
            return True
        start = source.find(quote, start + 1)
    return False


def _check_claim(where: str, claim: Claim, book: SourceBook, by_engineer: bool) -> list[Finding]:
    found: list[Finding] = []

    def add(check: str, message: str, level: str = "error") -> None:
        found.append(Finding(check, where, message, level))

    if RATING.search(claim.text):
        add("judgement", "It gives a rating or ranks the risk. Only a person may do that.")
    if match := RESULT.search(claim.text):
        add("judgement", f"It states a result (\"{match[0]}\"). A result must come from a tool or a test.")
    for kind, words in FEATURE_WORDS.items():
        if kind not in book.features and (match := words.search(claim.text)):
            add("feature", f"The part has no such feature: \"{match[0]}\".")

    if claim.source_kind == "engineer":
        if not by_engineer:
            add("source", "Only an engineer's own edit may name an engineer as the source.")
        elif not claim.source_id.strip():
            add("source", "Name the engineer.")
        else:
            add("source", f"Entered by {claim.source_id}. No document supports it.", "note")
        return found

    quote = ""
    if claim.source_kind == "none":
        if claim.quote or claim.source_id:
            add("source", "It names a source or a quote, but says it has none.")
        add("source", "No source. This is an assumption.", "assumption")
    else:
        source = book.get(claim.source_kind, claim.source_id)
        if source is None:
            add("source", f"There is no {claim.source_kind.replace('_', ' ')} called \"{claim.source_id}\".")
        elif not claim.quote.strip():
            add("quote", "It has no quote.")
        elif not quote_is_exact(claim.quote, source.text):
            add("quote", f"The quote is not in {claim.source_id} word for word.")
        elif len(claim.quote.split()) < min(MIN_QUOTE_WORDS, len(source.text.split())):
            add("quote", f"The quote is too short to show anything. Use at least {MIN_QUOTE_WORDS} words.")
        else:
            quote = claim.quote
            if source.assumed:
                add("source", f"{claim.source_id} itself rests on an assumed value.", "assumption")
            if source.kind == "library":
                add("source", "No engineer has approved the family library yet.", "note")

    stated = quantities(quote)
    for item in quantities(claim.text):
        if not supported(item, stated):
            add("number", f"{item} is not in the quoted words.")
    quoted_standards = standards(quote)
    for key, name in standards(claim.text).items():
        if key not in quoted_standards:
            add("standard", f"{name} is not in the quoted words.")
    for code in sorted(codes(claim.text) - codes(quote) - book.known_ids):
        add("code", f"{code} is not in the quoted words, and is not an ID in this project.")
    if (match := FOREIGN.search(claim.text)) and match[0].lower() not in quote.lower():
        add("feature", f"Nothing quoted mentions \"{match[0]}\".")
    return found


def _check_links(line: Line, book: SourceBook) -> list[Finding]:
    found = []
    for req_id in line.requirement_ids:
        if req_id not in book.requirement_ids:
            found.append(Finding("link", "requirement_ids", f"There is no requirement {req_id}."))
    if len(set(line.requirement_ids)) != len(line.requirement_ids):
        found.append(Finding("link", "requirement_ids", "A requirement is listed twice."))
    field = "test_id" if isinstance(line, DfmeaLine) else "existing_test_id"
    if test_id := getattr(line, field):
        test = book.get("test", test_id)
        if test is None:
            found.append(Finding("link", field, f"There is no planned test {test_id}."))
        elif not set(test.requirement_ids) & set(line.requirement_ids):
            found.append(Finding("link", field, f"{test_id} does not verify any requirement of this line."))
    return found


def _check_dfmea(line: DfmeaLine, book: SourceBook) -> list[Finding]:
    found = []
    if line.library_id and book.get("library", line.library_id) is None:
        found.append(Finding("link", "library_id", f"The library has no entry {line.library_id} for this part."))
    if line.feature and line.feature not in book.features:
        found.append(Finding("feature", "feature", f"The part has no {line.feature.replace('_', ' ')}."))
    if line.function.source_kind not in ("requirement", "engineer") or (
            line.function.source_kind == "requirement" and line.function.source_id not in line.requirement_ids):
        found.append(Finding("link", "function", "The function must quote a requirement of this line."))
    if not line.test_id:
        found.append(Finding("link", "test_id", "No planned test catches this yet.", "note"))
    return found


def _check_test(line: TestLine) -> list[Finding]:
    found = []
    new = {name: getattr(line, name) for name in ("name", "method", "setup", "measurement")}
    if line.existing_test_id:
        if extra := [name for name in (*new, "limit", "samples") if getattr(line, name)]:
            found.append(Finding("test", extra[0], "A planned test keeps its own set-up, limit and samples."))
        return found
    for name, value in new.items():
        if not value:
            found.append(Finding("test", name, f"A new test needs a {name}."))
    if line.limit is None:
        found.append(Finding("test", "limit", "Limit not agreed.", "note"))
    elif line.limit.source_kind not in ("requirement", "engineer"):
        found.append(Finding("test", "limit", "A limit must quote a requirement. Leave it out if none states one."))
    if line.samples is None:
        found.append(Finding("test", "samples", "Sample count not agreed.", "note"))
    elif line.samples.source_kind not in ("requirement", "test", "engineer"):
        found.append(Finding("test", "samples", "A sample count must quote a requirement or a planned test."))
    return found


def check_line(line: Line, book: SourceBook, *, by_engineer: bool = False) -> list[Finding]:
    """Check one line on its own. ``by_engineer`` allows claims that the engineer entered."""
    found = [finding for where, claim in claims(line).items() for finding in _check_claim(where, claim, book, by_engineer)]
    if isinstance(line, TestLine) and line.name:
        if invented := [str(item) for item in quantities(line.name)] + sorted(
                [*standards(line.name).values(), *(codes(line.name) - book.known_ids)]):
            found.append(Finding("number", "name", f"Keep figures out of the name: {', '.join(invented)}."))
    return found + _check_links(line, book) + (
        _check_dfmea(line, book) if isinstance(line, DfmeaLine) else _check_test(line))


def label(findings: Iterable[Finding]) -> Label:
    levels = {item.level for item in findings}
    return "Needs fixing" if "error" in levels else "Assumption" if "assumption" in levels else "Sourced"


def check_duplicates(lines: list[DfmeaLine]) -> list[Finding]:
    """Report a second line for the same requirement with the same library entry or the same failure mode."""
    found, seen = [], {}
    for line in lines:
        for req_id in dict.fromkeys(line.requirement_ids):
            for same in (("library", line.library_id), ("mode", normalise(line.failure_mode.text).lower().rstrip("."))):
                if not same[1]:
                    continue
                first = seen.setdefault((req_id, *same), line.line_id)
                if first != line.line_id:
                    found.append(Finding("duplicate", line.line_id, f"It repeats {first} for {req_id}."))
                    break
    return found


def check_coverage(lines: list[DfmeaLine], reasons: list[NoFailureMode], book: SourceBook,
                   asked: Iterable[str]) -> list[Finding]:
    """Every requirement asked about must have a failure mode or a reason, and not both."""
    asked = list(asked)
    covered = {req_id for line in lines for req_id in line.requirement_ids}
    excused = [item.requirement_id for item in reasons]
    found = [Finding("coverage", req_id, "It has no failure mode and no reason.") for req_id in asked
             if req_id not in covered and req_id not in excused]
    found += [Finding("coverage", req_id, "It has both a failure mode and a reason for none.")
              for req_id in dict.fromkeys(excused) if req_id in covered]
    for item in reasons:
        if item.requirement_id not in book.requirement_ids:
            found.append(Finding("link", item.requirement_id, "There is no such requirement."))
            continue
        if excused.count(item.requirement_id) > 1:
            found.append(Finding("duplicate", item.requirement_id, "It has two reasons."))
        if (item.kind == "covered") != bool(item.covered_by) or (item.covered_by and item.covered_by not in book.known_ids):
            found.append(Finding("link", item.requirement_id, "Name the existing failure mode that covers it."))
        wording = book.get("requirement", item.requirement_id).text
        if RATING.search(item.reason) or RESULT.search(item.reason):
            found.append(Finding("judgement", item.requirement_id, "The reason gives a rating or a result."))
        for quantity in quantities(item.reason):
            if not supported(quantity, quantities(wording)):
                found.append(Finding("number", item.requirement_id, f"{quantity} is not in the requirement."))
    return found
