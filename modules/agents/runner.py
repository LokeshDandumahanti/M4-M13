"""Run one agent role over the requirements in small groups, check every line, and keep a record of each step."""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import Field, ValidationError

from core.content import FeatureKind
from core.family import Strict, parse, read_yaml
from core.project import Project
from modules.agents.checks import Finding, Label, check_coverage, check_duplicates, check_line, label
from modules.agents.draft import DfmeaLine, NoFailureMode, TestLine
from modules.agents.model_client import ModelReply, ModelUnavailable, ask_json
from modules.agents.sources import SourceBook

ROLES = Path(__file__).resolve().parent / "roles"
MAX_RETRIES = 2
STATEMENTS = ("function", "failure_mode", "failure_effect", "failure_cause", "prevention", "detection")


class Role(Strict):
    id: str
    version: int
    batch_size: int = Field(ge=1, le=8)
    max_tokens: int
    temperature: float = Field(ge=0.0, le=1.0)
    instructions: str
    retry: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256((self.instructions + self.retry).encode("utf-8")).hexdigest()


def load_role(name: str) -> Role:
    path = ROLES / f"{name}.yaml"
    return parse(Role, read_yaml(path), path)


class DraftedLine(Strict):
    """A line with what the checks said. ``attempts`` counts the replies it took."""
    line: DfmeaLine | TestLine
    label: Label
    findings: tuple[Finding, ...]
    attempts: int


class DraftFile(Strict):
    """One draft. ``INCOMPLETE`` means the model stopped before everything was asked about."""
    schema_name: Literal["vaiper.ai_draft"] = "vaiper.ai_draft"
    schema_version: Literal["1.0.0"] = "1.0.0"
    role: str
    role_version: int
    prompt_sha256: str
    project: str
    model: str
    model_sha256: str
    created_at: str
    status: Literal["COMPLETE", "INCOMPLETE"]
    problem: str = ""
    asked: tuple[str, ...]
    absent: tuple[str, ...] = ()
    lines: tuple[DraftedLine, ...]
    no_failure_mode: tuple[NoFailureMode, ...]
    findings: tuple[Finding, ...]            # about the draft as a whole
    source_sha256: dict[str, str]
    based_on: dict[str, str] = {}            # other drafts this one was made from, by name and hash
    replies: int
    unusable_batches: int                    # groups with no readable reply after every retry


Ask = Callable[..., ModelReply]
Shown = dict[str, tuple[str, str]]           # source ID to its kind and ID in the book


class Request(NamedTuple):
    """What one group is asked, and the only sources it may name."""
    asked: list[Any]
    shown: Shown
    schema: dict


class Taken(NamedTuple):
    """What came out of one reply: the items it settled, the problems to send back, and the check results."""
    done: set[str]
    notes: list[str]
    results: list[dict]


def object_schema(properties: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}


def statement_schema(shown: Shown) -> dict:
    return object_schema({"text": {"type": "string"}, "source": {"enum": [*shown, "none"]}, "quote": {"type": "string"}})


def of_kind(shown: Shown, kind: str) -> list[str]:
    return [key for key, item in shown.items() if item[0] == kind]


def dfmea_schema(asked: list[str], shown: Shown, features: list[str]) -> dict:
    """The JSON the model must return. It can name only the IDs it was shown."""
    line = {"requirement_ids": {"type": "array", "items": {"enum": asked}, "minItems": 1},
            "library_id": {"enum": [*of_kind(shown, "library"), None]}, "feature": {"enum": [*features, None]},
            **{name: statement_schema(shown) for name in STATEMENTS},
            "cause_kind": {"enum": ["design", "process"]}, "test_id": {"enum": [*of_kind(shown, "test"), None]}}
    reason = {"requirement_id": {"enum": asked}, "kind": {"enum": ["document", "management", "other"]},
              "reason": {"type": "string"}}
    return object_schema({"lines": {"type": "array", "items": object_schema(line), "maxItems": len(asked)},
                    "no_failure_mode": {"type": "array", "items": object_schema(reason), "maxItems": len(asked)}})


def groups(asked: Iterable[str], size: int) -> list[list[str]]:
    """Keep requirements of one kind together, because one failure often breaks several of them."""
    by_kind: dict[str, list[str]] = defaultdict(list)
    for req_id in asked:
        by_kind[req_id.rsplit("-", 1)[0]].append(req_id)
    return [ids[i:i + size] for ids in by_kind.values() for i in range(0, len(ids), size)]


def shown_sources(book: SourceBook, asked: list[str]) -> Shown:
    """What one group may cite: its requirements, the assumptions they name, the library, the part and its tests."""
    shown = [("requirement", req_id) for req_id in asked]
    for req_id in asked:
        text = book.get("requirement", req_id).text
        shown += [("requirement", item.id) for item in book.of_kind("requirement")
                  if item.id not in asked and item.id in text.replace("(", " ").replace(")", " ").replace(",", " ").replace(".", " ").split()]
    shown += [(item.kind, item.id) for item in [*book.of_kind("library"), *book.of_kind("part"), *book.of_kind("public_record")]]
    shown += [("test", item.id) for item in book.of_kind("test") if set(item.requirement_ids) & set(asked)]
    result = {}
    for kind, source_id in dict.fromkeys(shown):
        if source_id in result:
            raise ValueError(f"Two sources are called {source_id}.")
        result[source_id] = (kind, source_id)
    return result


def read_statement(item: dict, shown: Shown) -> dict:
    """Turn the model's short form into a claim. An ID that was not shown is kept, so that the check names it."""
    kind, source_id = shown.get(item["source"], ("none", "") if item["source"] == "none" else ("requirement", item["source"]))
    return {"text": item["text"], "source_kind": kind, "source_id": source_id, "quote": item["quote"]}


def unreadable(error: Exception) -> str:
    if isinstance(error, ValidationError):
        return ".".join(str(part) for part in error.errors()[0]["loc"])
    return str(error) or type(error).__name__


def rows(data: dict, name: str) -> list:
    return data[name] if isinstance(data.get(name), list) else []


class Session:
    """One run of one role: asks, checks, sends back at most twice, and records every step."""

    def __init__(self, role: Role, book: SourceBook, out_dir: Path, project: Project, ask: Ask, seed: int):
        self.role, self.book, self.out_dir, self.project, self.ask, self.seed = role, book, out_dir, project, ask, seed
        self.steps, self.draft_path = out_dir / f"{role.id}_steps.jsonl", out_dir / f"{role.id}_draft.json"
        if self.steps.exists() or self.draft_path.exists():
            raise ValueError(f"{out_dir} already holds a draft. Use a new folder.")
        out_dir.mkdir(parents=True, exist_ok=True)
        self.kept: list[DraftedLine] = []
        self.refused: dict[str, DraftedLine] = {}
        self.model, self.replies, self.unusable = os.getenv("VAIPER_LLM_MODEL", "unknown"), 0, 0
        self.status, self.problem = "COMPLETE", ""

    def judge(self, line: DfmeaLine | TestLine, attempt: int, extra: Iterable[Finding] = ()) -> DraftedLine:
        findings = (*check_line(line, self.book), *extra)
        return DraftedLine(line=line, label=label(findings), findings=findings, attempts=attempt)

    def group(self, ids: list[str], request: Callable[[list[str]], Request],
              take: Callable[[dict, list[str], Shown, int], Taken]) -> None:
        open_ids, notes, readable = list(ids), [], False
        for attempt in range(1, MAX_RETRIES + 2):
            asked, shown, schema = request(open_ids)
            sources = [{"id": key, "kind": kind, "text": self.book.get(kind, source_id).text}
                       for key, (kind, source_id) in shown.items()]
            user = {"asked": asked, "sources": sources, **({"problems": notes} if notes else {})}
            messages = [{"role": "system", "content": self.role.instructions + ("\n" + self.role.retry if notes else "")},
                        {"role": "user", "content": json.dumps(user, ensure_ascii=False)}]
            reply = self.ask(messages, schema, self.project, max_tokens=self.role.max_tokens, seed=self.seed,
                             temperature=self.role.temperature)
            self.model, self.replies = reply.model, self.replies + 1
            taken = Taken(set(), [reply.problem], []) if reply.data is None else take(reply.data, open_ids, shown, attempt)
            readable |= reply.data is not None
            self._record(open_ids, attempt, shown, reply, taken)
            open_ids = [item for item in open_ids if item not in taken.done]
            if not open_ids:
                break
            notes = taken.notes or [f"{item}: it was not answered." for item in open_ids]
        # What is still refused stays visible, for each item that has nothing better.
        self.kept += {id(self.refused[item]): self.refused[item] for item in open_ids if item in self.refused}.values()
        self.unusable += not readable

    def _record(self, asked: list[str], attempt: int, shown: Shown, reply: ModelReply, taken: Taken) -> None:
        with self.steps.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps({
                "at": datetime.now(timezone.utc).isoformat(), "role": self.role.id, "role_version": self.role.version,
                "prompt_sha256": self.role.sha256, "model": reply.model,
                "model_sha256": os.getenv("VAIPER_LLM_MODEL_SHA256", "unknown"), "seed": self.seed,
                "temperature": self.role.temperature, "asked": asked, "attempt": attempt,
                "source_sha256": {f"{kind}:{key}": self.book.get(kind, key).sha256 for kind, key in shown.values()},
                "reply": reply.text, "problem": reply.problem, "checks": taken.results, "sent_back": taken.notes,
                "seconds": round(reply.seconds, 2), "usage": reply.usage}, ensure_ascii=False) + "\n")

    def all_groups(self, batches: list[list[str]], request, take, progress: Callable[[str], None]) -> None:
        for number, ids in enumerate(batches, start=1):
            try:
                self.group(ids, request, take)
            except ModelUnavailable as error:
                self.status, self.problem = "INCOMPLETE", f"Stopped at group {number} of {len(batches)}. {error}"
                return
            progress(f"Group {number} of {len(batches)}: {len(self.kept)} lines")

    def save(self, prefix: str, asked: Iterable[str], findings: Callable[[list], Iterable[Finding]], **extra) -> DraftFile:
        kept = [item.model_copy(update={"line": item.line.model_copy(update={"line_id": f"{prefix}-{i:02d}"})})
                for i, item in enumerate(self.kept, start=1)]
        draft = DraftFile(
            role=self.role.id, role_version=self.role.version, prompt_sha256=self.role.sha256, project=self.project.spec.id,
            model=self.model, model_sha256=os.getenv("VAIPER_LLM_MODEL_SHA256", "unknown"),
            created_at=datetime.now(timezone.utc).isoformat(), status=self.status, problem=self.problem, asked=tuple(asked),
            absent=self.book.absent, lines=tuple(kept), findings=tuple(findings([item.line for item in kept])),
            source_sha256={f"{item.kind}:{item.id}": item.sha256 for item in self.book.sources.values()},
            replies=self.replies, unusable_batches=self.unusable, **{"no_failure_mode": (), **extra})
        self.draft_path.write_text(draft.model_dump_json(indent=1) + "\n", encoding="utf-8", newline="\n")
        return draft


def run_agent(role: Role, book: SourceBook, out_dir: Path, project: Project, asked: Iterable[str], *,
              ask: Ask = ask_json, seed: int = 1, progress: Callable[[str], None] = lambda text: None) -> DraftFile:
    """Draft failure modes for ``asked``. A refused line goes back at most twice, then stays in the draft as "Needs fixing"."""
    asked = [req_id for req_id in dict.fromkeys(asked) if req_id not in book.absent]
    if unknown := [req_id for req_id in asked if req_id not in book.requirement_ids]:
        raise ValueError(f"There is no requirement {unknown[0]}.")
    session = Session(role, book, out_dir, project, ask, seed)
    reasons: list[NoFailureMode] = []
    features = sorted(book.features & set(FeatureKind.__args__))

    def request(open_ids: list[str]) -> Request:
        shown = shown_sources(book, open_ids)
        return Request(open_ids, shown, dfmea_schema(open_ids, shown, features))

    def take(data: dict, open_ids: list[str], shown: Shown, attempt: int) -> Taken:
        done, notes, results = set(), [], []
        for raw in rows(data, "lines"):
            try:
                line = DfmeaLine.model_validate({**raw, "line_id": "AI-DFMEA-00",
                                                 **{name: read_statement(raw[name], shown) for name in STATEMENTS}})
            except (ValidationError, KeyError, TypeError, AttributeError) as error:
                notes.append(f"A line could not be read ({unreadable(error)}).")
                continue
            extra = []
            if outside := sorted(set(line.requirement_ids) - set(open_ids)):
                extra.append(Finding("link", "requirement_ids", f"{', '.join(outside)} was not asked about."))
            if set(line.requirement_ids) <= done:
                extra.append(Finding("duplicate", "requirement_ids", "Another line in this reply already answers it."))
            item = session.judge(line, attempt, extra)
            results.append({"requirement_ids": line.requirement_ids, "label": item.label, "findings": item.findings})
            if item.label == "Needs fixing":
                notes += [f"{', '.join(line.requirement_ids)} {f.where}: {f.message}" for f in item.findings if f.level == "error"]
                session.refused.update({req_id: item for req_id in line.requirement_ids if req_id in open_ids})
            else:
                session.kept.append(item)
                done.update(line.requirement_ids)
        for raw in rows(data, "no_failure_mode"):
            try:
                reason = NoFailureMode.model_validate(raw)
            except ValidationError as error:
                notes.append(f"A reason could not be read ({unreadable(error)}).")
                continue
            if reason.requirement_id in done or reason.requirement_id not in open_ids:
                notes.append(f"{reason.requirement_id}: put it in one list only.")
            elif found := check_coverage([], [reason], book, []):
                notes += [f"{item.where}: {item.message}" for item in found]
            else:
                reasons.append(reason)
                done.add(reason.requirement_id)
        return Taken(done, notes, results)

    session.all_groups(groups(asked, role.batch_size), request, take, progress)
    return session.save("AI-DFMEA", asked, lambda lines: [*check_coverage(lines, reasons, book, asked), *check_duplicates(lines)],
                        no_failure_mode=tuple(reasons))
