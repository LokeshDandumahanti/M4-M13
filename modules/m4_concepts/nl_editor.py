"""Natural-language parameter editor for M4 concepts (Ollama + deterministic regex fallback)."""

from __future__ import annotations

import json
import re

from core.project import Project, load_project
from modules.llm_client import query_ollama
from schemas.pipeline import ConceptParameters


def explicit_parameter_changes(params: dict, instruction: str, project: Project | None = None) -> dict | None:
    """Resolve literal millimeter edits, including multiple dimensions in one instruction."""
    text = re.sub(r"^(?:please\s+|(?:can|could|would) you\s+)+", "", instruction.strip().lower())
    verbs = r"set|raise|change|increase|decrease|reduce|lower|make|adjust"
    if not re.match(rf"(?:{verbs})\b", text):
        return None
    aliases = {alias: field for field, values in (project or load_project()).aliases.items() for alias in values}
    names = "|".join(map(re.escape, sorted(aliases, key=len, reverse=True)))
    pattern = rf"(?:(?P<verb>{verbs})\s+)?(?:the\s+)?(?P<name>{names})\s+(?P<mode>to|by)\s+(?P<value>[+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:mm|millimeters?)?"
    changes = {}
    verb = "set"
    for clause in re.split(r"\s+(?:and|then)\s+|\s*[,;]\s*(?:and\s+)?", text.rstrip(".?!")):
        match = re.fullmatch(pattern, clause.strip())
        if not match:
            return None
        verb = match["verb"] or verb
        field = aliases[match["name"]]
        if field not in params:
            return None
        value = float(match["value"])
        if match["mode"] == "by":
            delta = -abs(value) if verb in {"decrease", "reduce", "lower"} else value
            value = params[field] + delta
        changes[field] = round(value, 3)
    return changes


def apply_nl_parameter_edit(
    params: ConceptParameters,
    instruction: str,
    project: Project | None = None,
) -> tuple[ConceptParameters, str, bool]:
    """Apply an engineer's text prompt (e.g. 'raise height to 62 mm') to ConceptParameters."""
    project = project or load_project()
    prompt = (
        "You are an engineering CAD parameter assistant. Update only the numeric fields requested.\n"
        f"Current parameters JSON: {params.model_dump_json()}\n"
        f"Engineer instruction: {instruction}\n"
        "Return ONLY valid JSON for the updated parameters."
    )
    llm_resp, used_llm = query_ollama(prompt, timeout_s=5.0, project=project)
    if used_llm and llm_resp:
        match = re.search(r"\{.*\}", llm_resp, re.DOTALL)
        if match:
            try:
                updated = project.concept(json.loads(match.group(0)))
                return updated, f"Updated via Ollama LLM for '{instruction}'", True
            except Exception:
                pass

    validated, note = parse_parameter_instruction(params, instruction, project)
    return validated, note, False


def parse_parameter_instruction(
    params: ConceptParameters, instruction: str, project: Project | None = None,
) -> tuple[ConceptParameters, str]:
    """Parse a single explicit dimension instruction without a model request."""
    project = project or load_project()
    text = instruction.lower()
    updates: dict[str, float] = {}

    num_match = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:mm)?", text)
    if not num_match:
        raise ValueError(f"Could not find a numeric dimension in instruction: '{instruction}'")
    val = float(num_match.group(1))

    matched_field: str | None = None
    for field_name, aliases in project.aliases.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", text) for alias in aliases):
            matched_field = field_name
            break

    if matched_field is None:
        raise ValueError(f"Could not map instruction '{instruction}' to a known parameter field")

    is_delta = any(kw in text for kw in ("by ", "increase by", "decrease by", "reduce by", "add "))
    if not hasattr(params, matched_field):
        raise ValueError(f"Template '{params.template_name}' has no {matched_field}")
    current_val = float(getattr(params, matched_field))
    if "decrease" in text or "reduce" in text or "lower" in text:
        new_val = current_val - abs(val) if is_delta else val
    else:
        new_val = current_val + val if is_delta else val

    updates[matched_field] = round(new_val, 3)
    # Check the pack's range and the project's tighter limits
    validated = project.concept({**params.model_dump(), **updates})
    return validated, f"Rule-parsed '{matched_field}' = {validated.model_dump()[matched_field]} mm"

