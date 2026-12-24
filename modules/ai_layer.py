"""AI first pass for the text of M9 to M13. The local model words it; the engine's facts decide what it may say.

Every number, unit and code in a draft must be stated in the facts it was given (``modules.agents.text_facts``).
A draft that adds one, or no answer from the model, leaves the rule-based text in place. Each call is written to the
run's AI log with its sources and whether the checks passed. No result, limit or approval comes from the model.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from modules.agents.text_facts import codes, normalise, quantities, supported
from modules.llm_client import query_ollama

LOG = "ai_log.jsonl"
MAX_WORDS = 120
# A draft may not turn a statement round. A negative word the facts do not use is taken as a changed meaning.
NEGATIONS = {"not", "no", "never", "cannot", "can't", "cant", "none", "neither", "nor", "without", "doesn't", "don't",
             "isn't", "aren't", "won't", "wasn't", "unable"}
# Sweeping or judging words turn a list of results into a verdict the facts did not give.
OVERCLAIMS = {"all", "every", "always", "fully", "completely", "successfully", "confirmed", "verified", "guaranteed",
              "safe", "well", "compliance", "compliant", "ensures", "ensuring", "correct", "correctly", "proper",
              "properly", "securely", "seamlessly", "alignment"}
WORD = re.compile(r"[a-z']+")


def model_name() -> str:
    return os.environ.get("OLLAMA_MODEL", "llama3.1:8b")


def check(text: str, facts: list[str]) -> list[str]:
    """What the draft says that the facts do not: numbers with units, codes, and an empty or overlong answer."""
    problems = []
    if not text.strip():
        return ["The answer is empty."]
    if len(text.split()) > MAX_WORDS:
        problems.append(f"The answer has more than {MAX_WORDS} words.")
    source = [q for fact in facts for q in quantities(fact)]
    problems += [f"Number not in the facts: {q}" for q in quantities(text) if not supported(q, source)]
    known = set().union(*(codes(fact) for fact in facts)) if facts else set()
    problems += [f"Code not in the facts: {c}" for c in sorted(codes(text) - known)]
    used = {w for fact in facts for w in WORD.findall(fact.lower())}
    words = set(WORD.findall(text.lower()))
    problems += [f"Negative word not in the facts: {w}" for w in sorted(words & NEGATIONS - used)]
    problems += [f"Sweeping word not in the facts: {w}" for w in sorted(words & OVERCLAIMS - used)]
    if re.search(r"(?m)^\s*(?:[-*•]|\d+[.)])\s", text):
        problems.append("The answer is a list, not sentences.")
    problems += _status_problems(text, facts)
    return problems


PASS_WORDS = {"pass", "passed", "passes", "passing", "met", "meets"}
FAIL_WORDS = {"fail", "failed", "fails", "failing", "missed", "misses"}
NAME = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:[_-][A-Za-z0-9]+)+\b")


def _status_of(fact: str) -> str | None:
    words = set(WORD.findall(fact.lower()))
    if words & FAIL_WORDS or "FAIL" in fact:
        return "fail"
    if words & PASS_WORDS or "PASS" in fact:
        return "pass"
    return None


FILLER = {"the", "a", "an", "at", "of", "for", "on", "in"}
CLAUSE = re.compile(r"(?<=[.;!?])\s+|,\s*|\s+(?:while|but|whereas|however)\s+", re.I)


def _subject(fact: str) -> str | None:
    """The words before a fact's colon, shortened to the first two that carry meaning ("Tool access")."""
    if ":" not in fact:
        return None
    words = [w for w in WORD.findall(fact.split(":", 1)[0].lower()) if w not in FILLER]
    return " ".join(words[:2]) or None


def _status_problems(text: str, facts: list[str]) -> list[str]:
    """A clause that names a feature, case or checked item may only call it passed or failed as its fact does."""
    status: dict[str, set[str]] = {}
    for fact in facts:
        if (state := _status_of(fact)) is not None:
            for name in {*(n.lower() for n in NAME.findall(fact)), _subject(fact)} - {None}:
                status.setdefault(name, set()).add(state)
    problems = []
    for clause in CLAUSE.split(text):
        words = set(WORD.findall(clause.lower()))
        said = "fail" if words & FAIL_WORDS else "pass" if words & PASS_WORDS else None
        if said is None:
            continue
        lowered = " ".join(WORD.findall(clause.lower().replace("-", " ")))
        for name, known in status.items():
            if " ".join(WORD.findall(name.replace("-", " ").replace("_", " "))) in lowered.replace("_", " ") \
                    and said not in known:
                problems.append(f"Calls {name} {said}ed, but its fact says {'/'.join(sorted(known))}.")
    return problems


def _clean(text: str) -> str:
    text = re.sub(r"^\s*(?:Here is|Sure|Certainly)[^\n]*\n+", "", text.strip(), flags=re.I)
    text = re.sub(r"^\s*(?:Good (?:morning|afternoon|evening)|Hello|Hi)[.,!]?\s*", "", text, flags=re.I)
    return normalise(text.replace("**", "").strip().strip('"'))


def draft(task: str, facts: list[str], fallback: str, *, module: str, step: str, run: Path | None = None,
          project=None, timeout_s: float = 60.0, model: str | None = None) -> dict:
    """Ask the local model to write ``task`` from ``facts``. Returns the text to show and where it came from."""
    prompt = (
        "You write short text for an engineering review. Use only the facts below. Copy every number, unit and code "
        "exactly as written in the facts; do not round, convert, count or add any. Keep the meaning of each fact "
        "exactly; do not turn a statement round. Add nothing the facts do not say. No greeting, no headings, no lists, "
        f"no numbering. Plain sentences, at most {MAX_WORDS // 2} words.\n\n"
        f"Task: {task}\n\nFacts:\n" + "\n".join(f"- {fact}" for fact in facts) + "\n\nText:")
    reply, answered = query_ollama(prompt, model=model or model_name(), timeout_s=timeout_s, project=project)
    result = {"text": fallback, "source": "rules", "model": model or model_name(), "checked": True}
    if not answered or not reply:
        result["reason"] = "No local model answered, so the rule-based text is shown."
    else:
        text = _clean(reply)
        problems = check(text, facts)
        if problems:
            result.update(reason="The model's draft was not used: " + "; ".join(problems[:4]), rejected=text)
        else:
            result.update(text=text, source="model")
    if run is not None:
        _log(run, module, step, facts, result)
    return result


def _log(run: Path, module: str, step: str, facts: list[str], result: dict) -> None:
    entry = {
        "module_id": module, "step_name": step,
        "sources_used": [f"{result['source']}:{result['model']}" if result["source"] == "model" else "rules"],
        "inputs_summary": f"{len(facts)} facts from the engine report",
        "output_path": f"{module.lower()} report",
        "deterministic_checks_passed": result["source"] == "model",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ai_draft": {k: v for k, v in result.items() if k in ("source", "model", "reason")},
    }
    with (run / LOG).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
