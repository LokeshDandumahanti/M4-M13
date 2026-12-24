"""CalculiX solver deck (.inp) generator and SOP checker for M8."""

from __future__ import annotations

import math
from pathlib import Path
import re

from core.project import Project, load_project
from modules.llm_client import query_ollama
from schemas.pipeline import DvpLoadCase, Interface, MeshQualityReport, SolverDeckArtifact, TaggedRegion


def _support_nodes(sets_path: Path, contact: Interface, couplings: list[Interface]) -> list[int]:
    """Return contact nodes that are independent of every rigid coupling."""
    face = "NSET_" + contact.region_tag.upper()
    coupled = [f"{item.set_name}_COUPLED" for item in couplings]
    node_sets = {}
    current = None
    for line in sets_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("**"):
            continue
        if line.startswith("*"):
            header = re.match(r"^\*NSET\s*,\s*NSET\s*=\s*([^,\s]+)\s*$", line, re.IGNORECASE)
            current = header[1].upper() if header and header[1].upper() in {face, *coupled} else None
            if current:
                node_sets.setdefault(current, set())
        elif current:
            node_sets[current].update(int(node) for node in line.split(",") if node.strip())
    if missing := sorted(name for name in {face, *coupled} if not node_sets.get(name)):
        raise ValueError(f"Contact support requires populated mesh node sets: {', '.join(missing)}")
    dependent: set[int] = set()
    for item, name in zip(couplings, coupled):
        if dependent & node_sets[name]:
            raise ValueError(f"A mesh node cannot belong to two rigid couplings. Interface '{item.id}' overlaps another.")
        dependent |= node_sets[name]
    return sorted(node_sets[face] - dependent)


def _contact_supports(case: DvpLoadCase, project: Project, sets_path: Path) -> list[tuple[Interface, int, list[int]]]:
    """Contact interfaces switched on for this case, with the direction and nodes they hold."""
    active = []
    for item in project.interfaces("contact"):
        if case.load_case_id not in item.cases or item.region_tag not in case.fixture_tags:
            continue
        # The face bears on its neighbour but can lift off. A bilateral support is only
        # valid when a pure force presses the whole face down.
        axis = "xyz".index(item.bears_along[1])
        pressing = case.force_vector_N[axis] * (1.0 if item.bears_along[0] == "+" else -1.0) > 0.0
        others = [value for index, value in enumerate(case.force_vector_N) if index != axis]
        if case.analysis_type == "modal" or not pressing or any(others) or any(case.moment_vector_Nm):
            raise ValueError(f"{case.dvp_id}: contact '{item.id}' can lift off, so it needs a static case whose only "
                             f"load is a force along {item.bears_along}.")
        active.append((item, axis + 1, _support_nodes(sets_path, item, project.coupled)))
    return active


def check_sop_compliance(
    mesh_report: MeshQualityReport,
    available_nsets: set[str] | None = None,
    project: Project | None = None,
) -> tuple[bool, list[str]]:
    """Verify generated mesh and sets against the project's CAE SOP."""
    project = project or load_project()
    sop = project.sop
    deviations: list[str] = []

    expected_elem = sop["mesh"]["calculix_element_type"]
    if mesh_report.element_type != expected_elem:
        deviations.append(f"Element type {mesh_report.element_type} != SOP {expected_elem}")

    min_jac = sop["mesh"]["quality_limits"]["min_jacobian_ratio"]
    if mesh_report.min_jacobian < min_jac:
        deviations.append(f"Min Jacobian {mesh_report.min_jacobian:.3f} < SOP {min_jac:.3f}")

    max_ar = sop["mesh"]["quality_limits"]["max_aspect_ratio"]
    if mesh_report.max_aspect_ratio > max_ar:
        deviations.append(f"Max aspect ratio {mesh_report.max_aspect_ratio:.2f} > SOP {max_ar:.2f}")

    if available_nsets is not None:
        coupled = project.coupled
        required_sets = {f"{item.set_name}_COUPLED" for item in coupled} | {
            "NSET_" + item.region_tag.upper() for item in project.interfaces("fixed", "loaded", "contact")}
        missing = sorted(required_sets - available_nsets)
        if missing:
            deviations.append(f"Missing required connection node sets: {missing}")

    local = sop["mesh"]["local_refinement"]
    evidence = mesh_report.local_refinement_evidence
    for key, threshold, label in (
        ("hole_perimeter_min_elements", local["hole_perimeter_min_elements"], "hole perimeter elements"),
        ("fillet_min_elements_across_arc", local["fillet_min_elements_across_arc"], "fillet arc elements"),
        ("estimated_elements_through_thickness", local["min_elements_through_thickness"], "estimated elements through thickness"),
    ):
        value = evidence.get(key)
        if not isinstance(value, (int, float)):
            deviations.append(f"Unverified SOP local refinement: {label} measurement unavailable")
        elif value < threshold:
            deviations.append(f"SOP {label} {value:g} < required {threshold}")

    return len(deviations) == 0, deviations


def explain_sop_deviations(mesh_report: MeshQualityReport) -> str:
    """Use local LLM (or deterministic fallback) to explain any CAE SOP deviations."""
    if mesh_report.sop_compliant:
        return "All mesh quality and node-set checks comply with cae_sop.yaml."
    prompt = (
        "Explain these CalculiX/Gmsh SOP deviations concisely and suggest one fix per item:\n"
        + "\n".join(mesh_report.sop_deviations)
    )
    llm_text, used_llm = query_ollama(prompt, timeout_s=5.0)
    if used_llm and llm_text:
        return llm_text
    return "SOP deviations detected: " + "; ".join(mesh_report.sop_deviations) + ". Refine local mesh size or check TaggedRegion bounding boxes."


def _mass_lines(project: Project, interface_centre, node: int, element: int, ref: int, rot: int) -> list[str]:
    """Hang the carried mass on its interface through rigid-arm equations. Zero arms are left out."""
    mass = project.spec.carried_mass
    x, y, z = project.mass_position(interface_centre)
    rx, ry, rz = (a - b for a, b in zip((x, y, z), interface_centre))
    rows = []
    for dof, arms in ((1, ((2, -rz), (3, ry))), (2, ((1, rz), (3, -rx))), (3, ((1, -ry), (2, rx)))):
        terms = [f"{node}, {dof}, 1.0, {ref}, {dof}, -1.0", *(f"{rot}, {axis}, {arm:.4f}" for axis, arm in arms if arm)]
        rows += [str(len(terms) + 1), ", ".join(terms)]
    return [
        f"*NODE, NSET={mass.set_name}",
        f"{node}, {x:.4f}, {y:.4f}, {z:.4f}",
        f"** {mass.attach_note}",
        "*EQUATION",
        *rows,
        f"** {mass.lump_note}",
        f"*ELEMENT, TYPE=MASS, ELSET=EMASS_{mass.id.upper()}",
        f"{element}, {node}",
        f"*MASS, ELSET=EMASS_{mass.id.upper()}",
        f"{project.carried_mass_tonne():g}",
    ]


def build_calculix_deck(
    dvp_case: DvpLoadCase,
    concept_id: str,
    mesh_inp_path: Path,
    sets_inp_path: Path,
    tagged_regions: list[TaggedRegion],
    mesh_report: MeshQualityReport,
    out_inp_path: Path,
    project: Project | None = None,
) -> SolverDeckArtifact:
    """Generate a complete CalculiX .inp solver deck for one DVP load case."""
    project = project or load_project()
    sop, spec, text = project.sop, project.requirements, project.spec.deck
    mat = dict(sop["material_model"])
    required_material = project.material
    material_values = {
        "E_MPa": float(required_material["E_MPa"]),
        "nu": float(required_material["nu"]),
        "density_tonne_mm3": float(required_material["density_kg_m3"]) * 1e-12,
        "yield_MPa": float(required_material["min_yield_MPa"]),
    }
    for key, value in material_values.items():
        if not math.isclose(float(mat[key]), value, rel_tol=1e-6, abs_tol=1e-12):
            raise ValueError(
                f"Material mismatch for {key}: SOP has {mat[key]}, requirements have {value}; reconcile inputs first"
            )
        mat[key] = value
    plastic_curve = mat.get("plastic_curve_true_stress_MPa_plastic_strain", [])
    if mat.get("plastic_curve_validated", False):
        if len(plastic_curve) < 2:
            raise ValueError("A validated plastic material curve requires at least two data points")
        parsed_curve = [(float(stress), float(strain)) for stress, strain in plastic_curve]
        if any(stress <= 0 or strain < 0 for stress, strain in parsed_curve):
            raise ValueError("Plastic curve stresses must be positive and strains nonnegative")
        if any(parsed_curve[i][1] <= parsed_curve[i - 1][1] for i in range(1, len(parsed_curve))):
            raise ValueError("Plastic curve strains must be strictly increasing")
        if any(parsed_curve[i][0] < parsed_curve[i - 1][0] for i in range(1, len(parsed_curve))):
            raise ValueError("Plastic curve stress must not decrease")
    region_map = {r.tag: r for r in tagged_regions}

    # Refuse to silently reinterpret a tag as another interface.
    fixed = project.interfaces("fixed")
    known = {item.region_tag for item in project.interfaces("fixed", "contact")}
    if unsupported := set(dvp_case.fixture_tags) - known:
        raise ValueError(f"{dvp_case.dvp_id}: fixture tags are not fixed or contact interfaces: {sorted(unsupported)}")
    if absent := [item.region_tag for item in fixed if item.region_tag not in dvp_case.fixture_tags]:
        raise ValueError(f"{dvp_case.dvp_id}: fixed interfaces are missing from fixture_tags: {absent}")
    target = next((item for item in project.interfaces("loaded") if item.region_tag == dvp_case.load_target_tag), None)
    if target is None:
        raise ValueError(f"{dvp_case.dvp_id}: load target is not a loaded interface: {dvp_case.load_target_tag}")
    if dvp_case.analysis_type in {"fatigue_post", "rig_test"}:
        raise ValueError(f"{dvp_case.analysis_type} is not a supported CalculiX deck analysis")
    if dvp_case.unload_after_load and dvp_case.analysis_type not in {"linear_static", "nonlinear_static"}:
        raise ValueError("Only static cases can include a load-removal step.")

    couplings = project.coupled
    start = project.family.recipe.first_reference_node
    references = {item.id: start + index for index, item in enumerate(couplings)}
    rotations = {item.id: start + len(couplings) + index for index, item in enumerate(couplings)}
    mass_node, mass_element = start + 2 * len(couplings), project.family.recipe.mass_element
    ref_id, rot_id = references[target.id], rotations[target.id]
    ref_set, unload_set = f"{target.set_name}_REF", f"{target.set_name}_UNLOAD_REF"

    needed = set(dvp_case.fixture_tags) | {item.region_tag for item in couplings}
    if missing_regions := needed - region_map.keys():
        raise ValueError(f"Missing CAD regions for {dvp_case.dvp_id}: {sorted(missing_regions)}")
    fx, fy, fz = dvp_case.force_vector_N
    mx, my, mz = (value * 1000.0 for value in dvp_case.moment_vector_Nm)
    supports = _contact_supports(dvp_case, project, sets_inp_path)
    nonlinear_solver = (sop.get("solver") or {}).get("nonlinear_static")
    if nonlinear_solver is not None and nonlinear_solver not in {"PARDISO", "SPOOLES", "PASTIX"}:
        raise ValueError(f"Unsupported nonlinear static solver in the CAE SOP: {nonlinear_solver}")
    nonlinear_static_card = f"*STATIC, SOLVER={nonlinear_solver}" if nonlinear_solver else "*STATIC"

    # Total force through each fixed coupling, read two ways: at its reference node and over its nodes.
    reactions = [line for item in fixed for line in (
        f"*NODE PRINT, NSET={item.set_name}_REF", "RF",
        f"*NODE PRINT, NSET={item.set_name}_COUPLED, TOTALS=ONLY", "RF")] if text.print_reactions else []

    lines: list[str] = [
        f"** VAIPER M8 CalculiX Deck | Concept: {concept_id} | DVP: {dvp_case.dvp_id} ({dvp_case.load_case_id})",
        f"** Analysis type: {dvp_case.analysis_type} | Reqs: {', '.join(dvp_case.req_ids)}",
        f"** Material source: {spec['document_id']} Rev {spec.get('revision', 'unspecified')} / {mat.get('plastic_curve_source', 'not specified')}",
        "** MATERIAL_MODEL_STATUS: VALIDATED" if mat.get("plastic_curve_validated", False)
        else "** MATERIAL_MODEL_STATUS: UNVALIDATED",
        "** FIXTURE_MODEL_STATUS: IDEALIZED_RIGID_COUPLINGS; validate against bolt, weld, contact and test-fixture behavior",
        f"** THICKNESS_MODEL_STATUS: {text.thickness_note}",
        f"** DVP_ACCEPTANCE_STATUS: {dvp_case.acceptance_status}",
        *[f"** MODELING_LIMITATION: {item}" for item in dvp_case.modeling_limitations],
        f"*INCLUDE, INPUT={mesh_inp_path.name}",
        f"*INCLUDE, INPUT={sets_inp_path.name}",
        "**",
        "** Reference and rotational nodes for bolt/fixture rigid-body couplings",
        "*NODE, NSET=NREF_NODES",
    ]
    for item in couplings:
        cx, cy, cz = region_map[item.region_tag].centroid_mm
        lines.append(f"{references[item.id]}, {cx:.4f}, {cy:.4f}, {cz:.4f}")
    lines.extend(f"{rotations[item.id]}, 0.0, 0.0, 0.0" for item in couplings)
    lines.extend([f"*NSET, NSET={ref_set}", str(ref_id)])
    if dvp_case.unload_after_load:
        lines.extend([f"*NSET, NSET={unload_set}", str(ref_id)])
    if reactions:
        lines.extend(line for item in fixed for line in (f"*NSET, NSET={item.set_name}_REF", str(references[item.id])))
    for item, _, nodes in supports:
        lines.extend(["** Pad support excludes rigid-body dependent nodes", f"*NSET, NSET={item.set_name}_SUPPORT"])
        for first in range(0, len(nodes), 16):
            lines.append(", ".join(str(node) for node in nodes[first:first + 16]))

    lines.extend([
        "**",
        f"** {text.coupling_note}",
        *(f"*RIGID BODY, NSET={item.set_name}_COUPLED, REF NODE={references[item.id]}, ROT NODE={rotations[item.id]}"
          for item in couplings),
        "**",
        f"** {text.material_note}",
        f"*MATERIAL, NAME={project.spec.material.deck_name}",
        "*ELASTIC",
        f"{mat['E_MPa']:.1f}, {mat['nu']:.3f}",
        "*DENSITY",
        f"{mat['density_tonne_mm3']:.4e}",
    ])

    if dvp_case.analysis_type == "nonlinear_static" or dvp_case.unload_after_load:
        if mat.get("plastic_curve_validated", False) and len(plastic_curve) >= 2:
            lines.extend(["*PLASTIC"])
            lines.extend(f"{float(stress):.3f}, {float(strain):.6f}" for stress, strain in plastic_curve)
        else:
            lines.append("** Plasticity omitted: validated coupon curve not supplied")

    lines.extend([
        f"*SOLID SECTION, ELSET=EALL, MATERIAL={project.spec.material.deck_name}",
    ])

    if dvp_case.analysis_type == "modal":
        mass = project.spec.carried_mass
        if mass is None:
            raise ValueError(f"{dvp_case.dvp_id}: a modal case needs a carried_mass in the project file.")
        holder = next(item for item in couplings if item.id == mass.interface)
        lines.extend(_mass_lines(project, region_map[holder.region_tag].centroid_mm, mass_node, mass_element,
                                 references[holder.id], rotations[holder.id]))

    lines.extend([
        "**",
        "** Boundary conditions selected by DVP fixture_tags",
        "*BOUNDARY",
        *(f"{node}, 1, 3, 0.0" for item in fixed for node in (references[item.id], rotations[item.id])),
    ])
    lines.extend(f"{item.set_name}_SUPPORT, {dof}, {dof}, 0.0" for item, dof, _ in supports)
    lines.append("**")

    if dvp_case.analysis_type == "modal":
        lines.extend([
            "*STEP",
            "*FREQUENCY",
            str(project.family.recipe.modes),
            "*NODE FILE",
            "U",
            "*END STEP",
        ])
    elif dvp_case.analysis_type == "nonlinear_static":
        lines.extend([
            "*STEP, NLGEOM, INC=100",
            nonlinear_static_card,
            "0.1, 1.0, 1e-4, 0.2",
            "*CLOAD",
            f"{ref_id}, 1, {fx:.2f}",
            f"{ref_id}, 2, {fy:.2f}",
            f"{ref_id}, 3, {fz:.2f}",
            f"{rot_id}, 1, {mx:.2f}",
            f"{rot_id}, 2, {my:.2f}",
            f"{rot_id}, 3, {mz:.2f}",
            f"*NODE PRINT, NSET={ref_set}",
            "U",
            *reactions,
            "*EL PRINT, ELSET=EALL",
            "S, PEEQ",
            "*NODE FILE",
            "U",
            "*EL FILE",
            "S, PEEQ",
            "*END STEP",
        ])
    else:
        lines.extend([
            "*STEP",
            "*STATIC",
            "*CLOAD",
            f"{ref_id}, 1, {fx:.2f}",
            f"{ref_id}, 2, {fy:.2f}",
            f"{ref_id}, 3, {fz:.2f}",
            f"{rot_id}, 1, {mx:.2f}",
            f"{rot_id}, 2, {my:.2f}",
            f"{rot_id}, 3, {mz:.2f}",
            f"*NODE PRINT, NSET={ref_set}",
            "U",
            *reactions,
            "*EL PRINT, ELSET=EALL",
            "S",
            "*NODE FILE",
            "U",
            "*EL FILE",
            "S",
            "*END STEP",
        ])

    if dvp_case.unload_after_load:
        lines.extend([
            "** Remove all applied point loads and keep the existing fixtures.",
            "*STEP",
            "*STATIC",
            "*CLOAD, OP=NEW",
            f"{ref_id}, 3, 0.0",
            f"*NODE PRINT, NSET={unload_set}, FREQUENCY=99999",
            "U",
            "*NODE FILE",
            "U",
            "*END STEP",
        ])

    out_inp_path.parent.mkdir(parents=True, exist_ok=True)
    out_inp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return SolverDeckArtifact(
        dvp_id=dvp_case.dvp_id,
        concept_id=concept_id,
        inp_path=str(out_inp_path),
        mesh_report=mesh_report,
    )

