"""M7: Design Verification Plan (DVP) and RTM v1 generator from the project data and DFMEA."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field

from core.content import applies
from core.probes import check_probes
from core.project import Project, load_project
from schemas.pipeline import AcceptanceCheck, DfmeaRow, DvpLoadCase, Interface


class PlannedVerification(BaseModel):
    dvp_id: str
    name: str
    scope: str
    acceptance_criterion: str
    req_ids: list[str]
    load_case_ids: list[str] = Field(default_factory=list)
    sample_plan: str = "To be confirmed if applicable"
    evidence_status: str = "PLANNED"


class DvpPackage(BaseModel):
    schema_name: Literal["vaiper.dvp_package"] = "vaiper.dvp_package"
    schema_version: str = "1.1.0"
    document_id: str
    source_revision: str = ""
    interfaces: list[Interface] = Field(default_factory=list)
    cae_load_cases: list[DvpLoadCase]
    physical_tests: list[DvpLoadCase]
    planned_verification: list[PlannedVerification]
    requirements: dict[str, dict]
    dfmea_links: dict[str, list[str]]
    rtm_links: dict[str, list[str]]  # req_id -> list of dvp_ids


def generate_dvp_from_spec(
    project: Project | None = None,
    dfmea_rows: list[DfmeaRow] | None = None,
    out_dir: Path | None = None,
    feature_kinds: set[str] | None = None,
) -> DvpPackage:
    """Generate the CAE load cases, physical tests and RTM v1 links that the project lists.

    ``feature_kinds`` leaves out the tests of features that the concept does not have.
    """
    project = project or load_project()
    spec, text = project.requirements, project.fill
    cases = {case["id"]: case for case in spec["load_cases"]}
    if missing := sorted(set(project.load_cases.must_be_planned) - cases.keys()):
        raise ValueError(f"Requirements file is missing load case {', '.join(missing)}")
    held_at = [item.region_tag for item in [*project.interfaces("fixed"), *project.interfaces("contact")]]
    loaded = {item.id: item.region_tag for item in project.interfaces("loaded")}

    cae_cases = []
    for case in project.load_cases.cases:
        target = case.loaded or next(iter(loaded))
        if target not in loaded:
            raise ValueError(f"{case.dvp_id}: '{target}' is not a loaded interface.")
        force = project.case_force(case)
        cae_cases.append(DvpLoadCase(
            dvp_id=case.dvp_id,
            load_case_id=case.load_case_id,
            name=text(case.name),
            verification_type="CAE",
            analysis_type=case.analysis_type,
            req_ids=project.requirement_ids(case.req_ids),
            fixture_tags=held_at,
            load_target_tag=loaded[target],
            force_vector_N=force,
            moment_vector_Nm=project.case_moment_Nm({
                "id": case.load_case_id, "force_vector_N": force, "applied_at": case.applied_at,
                "moment_vector_Nm": project.lookup(case.moment) if case.moment else (0.0, 0.0, 0.0)}),
            unload_after_load=case.unload_after_load,
            acceptance_criterion=text(case.acceptance_criterion),
            acceptance_status=case.acceptance_status,
            modeling_limitations=[text(item) for item in case.modeling_limitations],
            probes=list(case.probes),
            acceptance_checks=[AcceptanceCheck(metric=check.metric, operator=check.operator,
                                               limit=float(project.lookup(check.limit)), unit=check.unit)
                               for check in case.acceptance_checks],
        ))
        check_probes(case.dvp_id, cae_cases[-1].probes, cae_cases[-1].acceptance_checks,
                     project.interfaces("loaded"), loaded[target])

    physical_tests = [
        DvpLoadCase(
            dvp_id=test.dvp_id,
            load_case_id=test.load_case_id,
            name=text(test.name),
            verification_type="PHYSICAL_TEST",
            analysis_type="rig_test",
            req_ids=project.requirement_ids(test.req_ids),
            fixture_tags=list(test.fixture_tags),
            load_target_tag=test.load_target_tag,
            report_criteria=[item.model_copy(update={"text": text(item.text)}) for item in test.report_criteria],
            acceptance_criterion=text(test.acceptance_criterion),
            sample_size=test.sample_size,
            instrumentation=list(test.instrumentation),
        )
        for test in project.verification.tests if applies(test, feature_kinds)
    ]

    requirements = spec["requirements"]
    planned = [PlannedVerification.model_validate(row) for row in
               (project.lookup(project.verification.planned) if project.verification.planned else [])]
    planned += [PlannedVerification.model_validate(row) for needs, row in project.approved_tests
                if needs is None or feature_kinds is None or needs in feature_kinds]
    activities = {case.dvp_id: case for case in [*cae_cases, *physical_tests, *planned]}
    if len(activities) != len(cae_cases) + len(physical_tests) + len(planned):
        raise ValueError("Duplicate DVP activity ID")
    rtm_links: dict[str, list[str]] = {}
    for case in activities.values():
        for req_id in case.req_ids:
            if req_id not in requirements:
                raise ValueError(f"{case.dvp_id} refers to unknown requirement {req_id}")
            rtm_links.setdefault(req_id, [])
            if case.dvp_id not in rtm_links[req_id]:
                rtm_links[req_id].append(case.dvp_id)
    if missing := sorted(requirements.keys() - rtm_links.keys()):
        raise ValueError(f"Requirements without planned evidence: {missing}")
    for case in cases.values():
        if unknown := sorted(set(case["req_ids"]) - requirements.keys()):
            raise ValueError(f"{case['id']} refers to unknown requirements: {unknown}")
    represented_cases = {case.load_case_id for case in [*cae_cases, *physical_tests]}
    for activity in planned:
        if unknown := sorted(set(activity.load_case_ids) - cases.keys()):
            raise ValueError(f"{activity.dvp_id} refers to unknown load cases: {unknown}")
        represented_cases.update(activity.load_case_ids)
    if missing := sorted(set(project.load_cases.must_be_planned) - represented_cases):
        raise ValueError(f"Load cases without planned evidence: {missing}")

    dfmea_links = {}
    for row in dfmea_rows or []:
        reqs = set(row.function_and_req_ids)
        if unknown := sorted(reqs - requirements.keys()):
            raise ValueError(f"{row.item_id} refers to unknown requirements: {unknown}")
        detection = activities.get(row.linked_dvp_id)
        if detection is None or not reqs.intersection(detection.req_ids):
            raise ValueError(f"{row.item_id} has an invalid detection link: {row.linked_dvp_id}")
        dfmea_links[row.item_id] = [detection.dvp_id]

    pkg = DvpPackage(
        document_id=spec["document_id"],
        source_revision=spec.get("revision", ""),
        interfaces=project.interfaces(),
        cae_load_cases=cae_cases,
        physical_tests=physical_tests,
        planned_verification=planned,
        requirements=requirements,
        dfmea_links=dfmea_links,
        rtm_links=dict(sorted(rtm_links.items())),
    )

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "dvp_package.json").write_text(pkg.model_dump_json(indent=2), encoding="utf-8")
        export_strictdoc_rtm(pkg, out_dir / "rtm_v1.sdoc")

    return pkg


def export_strictdoc_rtm(pkg: DvpPackage, out_path: Path) -> Path:
    """Export DVP and requirement links in StrictDoc (.sdoc) format for RTM v1 traceability."""
    def parent_links(req_ids: list[str]) -> list[str]:
        lines = ["RELATIONS:"]
        for req_id in req_ids:
            lines.extend(["- TYPE: Parent", f"  VALUE: {req_id}"])
        return lines

    lines = [
        "[DOCUMENT]",
        f"TITLE: {pkg.document_id} - Design Verification Plan & RTM v1",
        "",
        "[SECTION]",
        "TITLE: Verification Activities & Requirement Links",
        "",
    ]
    for case in pkg.cae_load_cases + pkg.physical_tests:
        lines.extend([
            "[REQUIREMENT]",
            f"UID: {case.dvp_id}",
            f"TITLE: {case.name}",
            "STATEMENT: >>>",
            f"Type: {case.verification_type} ({case.analysis_type}) | Covers: {', '.join(case.req_ids)}",
            f"Acceptance: {case.acceptance_criterion}",
            "<<<",
            *parent_links(case.req_ids),
            "",
        ])
    for activity in pkg.planned_verification:
        lines.extend([
            "[REQUIREMENT]", f"UID: {activity.dvp_id}", f"TITLE: {activity.name}", "STATEMENT: >>>",
            f"Type: {activity.scope} | Evidence: {activity.evidence_status} | Samples: {activity.sample_plan}",
            f"Covers: {', '.join(activity.req_ids)}", f"Acceptance: {activity.acceptance_criterion}", "<<<",
            *parent_links(activity.req_ids), "",
        ])
    lines.extend(["[/SECTION]", "", "[SECTION]", "TITLE: Source requirements and planned evidence", ""])
    for req_id, evidence in pkg.rtm_links.items():
        source = pkg.requirements[req_id]
        lines.extend([
            "[REQUIREMENT]", f"UID: {req_id}", "STATEMENT: >>>",
            f"Source: {pkg.document_id} Rev {pkg.source_revision}, section {source['section']}. Priority: {source['priority']}.",
            f"Planned verification: {', '.join(evidence)}", "<<<", "",
        ])
    lines.append("[/SECTION]")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path

