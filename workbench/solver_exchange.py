"""Offline solver exchange and an explicitly separate numerical verification case.

Imported numbers are untrusted external observations. Agreement never grants
engineering approval and never replaces the source run's simulation evidence.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import subprocess
import threading
import uuid
import zipfile

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from workbench import simulation_view as simulation

MAX_IMPORT_BYTES = 256 * 1024
MAX_EXPORT_BYTES = 512 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{64}")
_benchmark_lock = threading.Lock()
CAPABILITIES = {"local_only": True, "network_access": False, "export": True,
                "manual_import": True, "independent_benchmark": True}
DEFINITIONS = {
    "displacement_magnitude": {"unit": "mm", "region": "surface_nodes", "statistic": "maximum",
        "basis": "nodal_vector_magnitude", "field": "displacement", "relative_tolerance": 0.001,
        "absolute_tolerance": 1e-6},
    "von_mises": {"unit": "MPa", "region": "surface_nodes", "statistic": "maximum",
        "basis": "nodal_extrapolated_averaged_tensor", "field": "von_mises", "relative_tolerance": 0.001,
        "absolute_tolerance": 1e-3},
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read(path, fallback=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return fallback


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _case(run, case_id):
    run = Path(run).resolve()
    if not isinstance(case_id, str) or not simulation.SAFE.fullmatch(case_id) or case_id.startswith("."):
        raise FileNotFoundError("Choose a saved simulation case.")
    entry = next((item for item in simulation._case_entries(run) if item["id"] == case_id), None)
    if entry is None:
        raise FileNotFoundError("Simulation case not found.")
    return run, entry


def _source(run, case_id):
    run, entry = _case(run, case_id)
    inputs = simulation._input_files(run / entry["deck"], run)
    paths = [path for path, _ in inputs]
    manifest = _read(run / "m8_cae/deck_manifest.json", {})
    concept = manifest.get("concept_id") or _read(run / "m8_cae/mesh_report.json", {}).get("concept_id")
    if isinstance(concept, str) and simulation.SAFE.fullmatch(concept):
        step = simulation._inside(run / "m4_concepts" / (concept + ".step"), run)
        if step.is_file():
            paths.append(step)
    for relative in ["m7_dvp/dvp_package.json", "m8_cae/deck_manifest.json", "m8_cae/mesh_report.json",
                     "m8_cae/preflight_report.json"]:
        path = simulation._inside(run / relative, run)
        if path.is_file():
            paths.append(path)
    files = [{"path": path.relative_to(run).as_posix(), "sha256": _digest(path), "bytes": path.stat().st_size}
             for path in sorted(set(paths))]
    if sum(item["bytes"] for item in files) > MAX_EXPORT_BYTES:
        raise ValueError("This source case exceeds the offline export size limit.")
    stamp = {"case_id": case_id, "files": files, "units": simulation.UNITS}
    fingerprint = hashlib.sha256(json.dumps(stamp, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    text = (run / entry["deck"]).read_text(encoding="utf-8")
    statuses = {}
    for name in ["MATERIAL_MODEL_STATUS", "FIXTURE_MODEL_STATUS", "THICKNESS_MODEL_STATUS"]:
        match = re.search(r"(?m)^\*\*\s*" + name + r":\s*(.+)$", text)
        statuses[name.lower()] = match[1].strip() if match else "UNKNOWN"
    open_checks = []
    if not any(item["path"].endswith(".step") for item in files):
        open_checks.append("No exact STEP file was available; the finite-element mesh and deck remain the geometry source.")
    return {"run": run.name, "case_id": case_id, "source_case_fingerprint": fingerprint,
            "case": entry, "units": simulation.UNITS, "files": files, "model_status": statuses,
            "open_checks": open_checks}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, str_strip_whitespace=True)


class SourceFile(StrictModel):
    path: str = Field(min_length=1, max_length=240)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("path")
    @classmethod
    def safe_relative(cls, value):
        path = PurePosixPath(value)
        if "\\" in value or path.is_absolute() or ".." in path.parts or ":" in value:
            raise ValueError("Source paths must be relative names from the exported manifest.")
        return value


class Setup(StrictModel):
    geometry: str = Field(min_length=1, max_length=80)
    mesh: str = Field(min_length=1, max_length=80)
    material: str = Field(min_length=1, max_length=80)
    loads: str = Field(min_length=1, max_length=80)
    constraints: str = Field(min_length=1, max_length=80)
    analysis_type: str = Field(min_length=1, max_length=80)
    reference: str = Field(min_length=1, max_length=500)
    independent_execution: bool


class ResultArtifact(StrictModel):
    name: str = Field(min_length=1, max_length=180)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("name")
    @classmethod
    def filename(cls, value):
        if Path(value).name != value or any(c in value for c in "/\\:") or value.startswith("."):
            raise ValueError("Result artifact must be a filename, not a local path.")
        return value


class Metric(StrictModel):
    name: str = Field(min_length=1, max_length=80)
    value: float
    unit: str = Field(min_length=1, max_length=30)
    region: str = Field(min_length=1, max_length=100)
    statistic: str = Field(min_length=1, max_length=60)
    basis: str = Field(min_length=1, max_length=120)
    frame_index: int = Field(ge=0, le=100000)
    frame_step: int = Field(ge=1, le=100000)
    frame_value: float


class ExternalResult(StrictModel):
    schema_version: str = Field(pattern=r"^1\.0$")
    provider: str = Field(min_length=1, max_length=100)
    solver: str = Field(min_length=1, max_length=100)
    solver_version: str = Field(min_length=1, max_length=100)
    run_reference: str = Field(min_length=1, max_length=500)
    source_case_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    load_case_id: str = Field(min_length=1, max_length=100)
    source_files: list[SourceFile] = Field(min_length=1, max_length=48)
    setup: Setup
    result_artifact: ResultArtifact
    metrics: list[Metric] = Field(min_length=1, max_length=40)


def _template(source):
    return {"schema_version": "1.0", "provider": "External analysis team", "solver": "Enter solver name",
        "solver_version": "Enter version", "run_reference": "Enter independent solve/report reference",
        "source_case_fingerprint": source["source_case_fingerprint"], "load_case_id": source["case_id"],
        "source_files": [{key: item[key] for key in ["path", "sha256"]} for item in source["files"]],
        "setup": {"geometry": "EXACT_EXPORTED_SOURCE", "mesh": "EXACT_EXPORTED_SOURCE",
            "material": "EXACT_EXPORTED_SOURCE", "loads": "EXACT_EXPORTED_SOURCE", "constraints": "EXACT_EXPORTED_SOURCE",
            "analysis_type": source["case"]["analysis_type"], "reference": "Enter setup audit reference", "independent_execution": True},
        "result_artifact": {"name": "independent-results.json", "sha256": "0" * 64},
        "metrics": [{"name": name, "value": 0.0, "unit": item["unit"], "region": item["region"],
            "statistic": item["statistic"], "basis": item["basis"], "frame_index": 0,
            "frame_step": 1, "frame_value": 1.0} for name, item in DEFINITIONS.items()]}


def _local_reference(run, case_id, frame_index):
    result = simulation.view(run, case_id, frame_index)
    metrics = {}
    if result["status"] == "FIELDS_AVAILABLE":
        for name, definition in DEFINITIONS.items():
            field = result["fields"].get(definition["field"])
            if field:
                values = field.get("magnitude") if name == "displacement_magnitude" else field.get("values")
                if values and all(math.isfinite(x) for x in values):
                    metrics[name] = max(values)
    trace = {"status": result["status"], "frame_index": result.get("selected_frame"),
        "frame": result.get("frame"), "engineering_validity": result["engineering_validity"],
        "result_source": result["provenance"].get("result_file"), "metrics": metrics}
    execution = result["provenance"].get("evidence", {}).get("execution") or {}
    trace["execution"] = execution
    trace["exact_exported_deck_execution"] = not execution or execution.get("deck_sha256") == _digest(Path(run) / result["case"]["deck"])
    relative = (trace["result_source"] or {}).get("path")
    if relative:
        trace["result_sha256"] = _digest(simulation._inside(Path(run) / relative, Path(run)))
    trace["fingerprint"] = hashlib.sha256(json.dumps(trace, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return trace


def export_case(run: Path, case_id: str):
    run = Path(run).resolve()
    source = _source(run, case_id)
    name = case_id + "-" + source["source_case_fingerprint"][:12]
    folder = run / "solver_exchange"
    brief = {"schema_version": "1.0", "created_at": _now(), **source, "capabilities": CAPABILITIES,
        "engineering_approval": False, "instructions": [
            "This is an offline source bundle. No data has been sent to another service.",
            "Use the exact exported geometry, mesh, material, loads and constraints; record any change explicitly.",
            "Report the statistic, region, frame and stress averaging basis; unlike quantities cannot be compared.",
            "Imported agreement does not validate material, contacts, fixtures or physical behavior."],
        "import_template": _template(source)}
    _write(folder / (name + ".json"), brief)
    temporary = folder / (name + "." + uuid.uuid4().hex + ".tmp")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        archive.writestr("case-brief.json", json.dumps(brief, indent=2, allow_nan=False))
        archive.writestr("result-import-template.json", json.dumps(brief["import_template"], indent=2, allow_nan=False))
        for item in source["files"]:
            archive.write(simulation._inside(run / item["path"], run), item["path"])
    with zipfile.ZipFile(temporary) as archive:
        for item in source["files"]:
            with archive.open(item["path"]) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                    raise ValueError("A source file changed while its bundle was written. Export it again.")
    # Detect source mutations during compression before exposing this bundle.
    if _source(run, case_id)["source_case_fingerprint"] != source["source_case_fingerprint"]:
        raise ValueError("The source case changed during export. Export it again.")
    target = folder / (name + ".zip")
    temporary.replace(target)
    metadata = {"file": target.relative_to(run).as_posix(), "brief_file": (folder / (name + ".json")).relative_to(run).as_posix(),
        "source_case_fingerprint": source["source_case_fingerprint"], "zip_sha256": _digest(target),
        "created_at": brief["created_at"], "case_id": case_id, "local_only": True, "engineering_approval": False}
    _write(folder / (name + ".export.json"), metadata)
    return metadata


def import_result(run: Path, case_id: str, payload: dict):
    run = Path(run).resolve()
    try:
        encoded = json.dumps(payload, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("External results must be finite JSON values.") from error
    if len(encoded) > MAX_IMPORT_BYTES:
        raise ValueError("External results exceed the 256 KiB numeric JSON limit.")
    try:
        supplied = ExternalResult.model_validate(payload)
    except ValidationError as error:
        raise ValueError("Invalid external result schema: " + str(error)) from error
    source = _source(run, case_id)
    if any(value.casefold().startswith("enter ") for value in [supplied.solver, supplied.solver_version,
            supplied.run_reference, supplied.setup.reference]):
        raise ValueError("Replace the template solver, version and provenance reference placeholders.")
    if any(item.name in DEFINITIONS and item.value < 0 for item in supplied.metrics):
        raise ValueError("Displacement magnitudes and von Mises stresses cannot be negative.")
    if supplied.source_case_fingerprint != source["source_case_fingerprint"] or supplied.load_case_id != case_id:
        raise ValueError("The imported result does not identify the current source case. Export the current case first.")
    supplied_files = {item.path: item.sha256 for item in supplied.source_files}
    current_files = {item["path"]: item["sha256"] for item in source["files"]}
    if len(supplied_files) != len(supplied.source_files) or supplied_files != current_files:
        raise ValueError("Imported source file hashes do not match the exact current exported source.")
    if len({(item.name, item.frame_index) for item in supplied.metrics}) != len(supplied.metrics):
        raise ValueError("External metrics contain duplicate names for one frame.")
    if supplied.result_artifact.sha256 == "0" * 64:
        raise ValueError("Replace the template placeholder with the independent result artifact's SHA256.")
    setup = supplied.setup
    same_setup = all(getattr(setup, key) == "EXACT_EXPORTED_SOURCE" for key in ["geometry", "mesh", "material", "loads", "constraints"])
    same_setup = same_setup and setup.analysis_type == source["case"]["analysis_type"]
    references, results = {}, []
    for item in supplied.metrics:
        definition = DEFINITIONS.get(item.name)
        reason = None
        if definition is None:
            reason = "Unknown metric; no local definition is configured."
        elif any(getattr(item, key) != definition[key] for key in ["unit", "region", "statistic", "basis"]):
            reason = "Unit, region, statistic or stress/result basis differs from the local definition."
        elif not same_setup:
            reason = "The submitted setup does not identify the exact exported geometry, mesh, material, loads and constraints."
        elif not setup.independent_execution:
            reason = "No independent execution was declared."
        if reason is None:
            if item.frame_index not in references:
                try:
                    references[item.frame_index] = _local_reference(run, case_id, item.frame_index)
                except ValueError:
                    references[item.frame_index] = {"status": "FRAME_UNAVAILABLE", "metrics": {}, "frame_index": item.frame_index}
            local = references[item.frame_index]
            value = local["metrics"].get(item.name)
            if value is None:
                reason = "A current local nodal field for this exact frame and quantity is unavailable."
            elif not local.get("exact_exported_deck_execution", True):
                reason = "The retained local result used a modified execution deck rather than the exact exported deck."
            elif (local.get("frame") or {}).get("step") != item.frame_step or not math.isclose(
                    (local.get("frame") or {}).get("value", math.inf), item.frame_value, rel_tol=1e-8, abs_tol=1e-10):
                reason = "External step or frame value differs from the local result frame."
        else:
            value = None
        row = {**item.model_dump(), "external_value": item.value, "local_value": value,
            "status": "NOT_COMPARABLE", "reason": reason}
        if reason is None:
            delta = abs(item.value - value)
            allowed = max(definition["absolute_tolerance"], definition["relative_tolerance"] * abs(value))
            row.update(status="WITHIN_TOLERANCE" if delta <= allowed else "DIFFERS", absolute_difference=delta,
                allowed_difference=allowed, relative_tolerance=definition["relative_tolerance"],
                absolute_tolerance=definition["absolute_tolerance"], tolerance_source="Fixed verification comparison thresholds, not engineering acceptance limits.")
        results.append(row)
    identifier = uuid.uuid4().hex
    report = {"schema_version": "1.0", "id": identifier, "run": run.name, "case_id": case_id,
        "created_at": _now(), "source_case_fingerprint": source["source_case_fingerprint"], "currency": "CURRENT",
        "provider": supplied.provider, "solver": supplied.solver, "solver_version": supplied.solver_version,
        "independent_implementation_claimed": not any(name in supplied.solver.casefold() for name in ["calculix", "ccx"]),
        "comparison_status": "COMPARABLE" if any(item["status"] != "NOT_COMPARABLE" for item in results) else "NOT_COMPARABLE",
        "metrics": results, "local_references": {str(k): v for k, v in references.items()},
        "external_result": supplied.model_dump(), "engineering_approval": False, "capabilities": CAPABILITIES,
        "open_checks": ["External execution and artifact contents are user-supplied and have not been independently authenticated.",
            "The external artifact hash is retained as declared provenance; the artifact itself was not uploaded or read.",
            "Numerical agreement cannot validate material models, contact, fixtures, manufacturing scatter or physical tests.",
            "Engineering review remains required; this report never records approval."] + source["open_checks"]}
    _write(run / "solver_exchange" / (case_id + "-" + identifier + ".comparison.json"), report)
    return report


def status(run: Path, case_id: str):
    run = Path(run).resolve()
    source = _source(run, case_id)
    folder = run / "solver_exchange"
    exports, comparisons = [], []
    for path in sorted(folder.glob(case_id + "-*.export.json")):
        item = _read(path, {})
        if item.get("case_id") != case_id:
            continue
        item["currency"] = "CURRENT" if item.get("source_case_fingerprint") == source["source_case_fingerprint"] else "STALE"
        exports.append(item)
    for path in sorted(folder.glob(case_id + "-*.comparison.json")):
        item = _read(path, {})
        if item.get("case_id") != case_id:
            continue
        fresh = item.get("source_case_fingerprint") == source["source_case_fingerprint"]
        if fresh:
            for frame, reference in item.get("local_references", {}).items():
                if "fingerprint" not in reference:
                    continue
                try:
                    fresh = _local_reference(run, case_id, int(frame)).get("fingerprint") == reference["fingerprint"]
                except ValueError:
                    fresh = False
                if not fresh:
                    break
        item["currency"] = "CURRENT" if fresh else "STALE"
        comparisons.append(item)
    return {**source, "capabilities": CAPABILITIES, "exports": exports[-10:], "comparisons": comparisons[-10:],
        "import_template": _template(source), "benchmark": _read(folder / "verification-benchmark.json", {"status": "NOT_RUN"}),
        "engineering_approval": False,
        "open_checks": source["open_checks"] + ["Offline result exchange requires a documented independent solve and matching setup; no external service is configured or contacted."]}


BENCHMARK_DECK = """** Synthetic numerical verification only; not project engineering evidence.
*NODE
1,0,0,0
2,1,0,0
3,0,1,0
4,0,0,1
*ELEMENT,TYPE=C3D4,ELSET=EALL
1,1,2,3,4
*MATERIAL,NAME=VERIFICATION
*ELASTIC
210000,0.3
*SOLID SECTION,ELSET=EALL,MATERIAL=VERIFICATION
*BOUNDARY
1,1,3
2,1,3
3,1,3
*STEP
*STATIC
*CLOAD
4,3,100
*NODE FILE
U
*EL FILE
S
*END STEP
"""


def _scipy_tetrahedron():
    import numpy as np
    from scipy.linalg import solve
    xyz = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]])
    coordinates = np.column_stack([np.ones(4), xyz])
    gradients = np.linalg.inv(coordinates)[1:, :].T
    strain = np.zeros((6, 12))
    for i, (gx, gy, gz) in enumerate(gradients):
        col = 3 * i
        strain[0, col] = gx; strain[1, col + 1] = gy; strain[2, col + 2] = gz
        strain[3, col] = gy; strain[3, col + 1] = gx
        strain[4, col + 1] = gz; strain[4, col + 2] = gy
        strain[5, col] = gz; strain[5, col + 2] = gx
    young, poisson = 210000., .3
    shear = young / (2 * (1 + poisson))
    lame = young * poisson / ((1 + poisson) * (1 - 2 * poisson))
    constitutive = np.zeros((6, 6)); constitutive[:3, :3] = lame
    constitutive[np.arange(3), np.arange(3)] += 2 * shear
    constitutive[3:, 3:] = np.eye(3) * shear
    stiffness = abs(np.linalg.det(coordinates)) / 6 * strain.T @ constitutive @ strain
    displacement = np.zeros(12); load = np.zeros(12); load[11] = 100.
    displacement[9:] = solve(stiffness[9:, 9:], load[9:], assume_a="pos")
    tensor = constitutive @ strain @ displacement
    xx, yy, zz, xy, yz, zx = tensor
    vm = math.sqrt(((xx - yy)**2 + (yy - zz)**2 + (zz - xx)**2) / 2 + 3 * (xy**2 + yz**2 + zx**2))
    return {"displacement_vectors": displacement.reshape(4, 3).tolist(), "stress_components": tensor.tolist(), "von_mises_MPa": vm}


def run_benchmark(run: Path, case_id: str | None = None):
    """Run one four-node verification case; never solve or approve the user's part."""
    from modules.m8_cae_prep.ccx_runner import find_ccx_binary, solver_environment
    run = Path(run).resolve()
    if case_id is not None:
        _case(run, case_id)
    if not _benchmark_lock.acquire(blocking=False):
        raise ValueError("A numerical verification benchmark is already running.")
    try:
        executable = find_ccx_binary()
        if not executable:
            raise ValueError("CalculiX is not installed; the independent benchmark cannot run.")
        identifier = uuid.uuid4().hex
        folder = run / "solver_exchange" / ("verification-" + identifier)
        mesh_folder = folder / "m8_cae"; mesh_folder.mkdir(parents=True)
        deck = mesh_folder / "independent_tetra.inp"; deck.write_text(BENCHMARK_DECK, encoding="utf-8")
        env = solver_environment()
        for name in ["OMP_NUM_THREADS", "MKL_NUM_THREADS", "CCX_NPROC_STIFFNESS", "CCX_NPROC_EQUATION_SOLVER", "CCX_NPROC_RESULTS"]:
            env[name] = "1"
        completed = subprocess.run([str(executable), "-i", "independent_tetra"], cwd=mesh_folder,
            env=env, capture_output=True, text=True, timeout=30, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        (folder / "calculix.log").write_text(completed.stdout + "\n" + completed.stderr, encoding="utf-8")
        if completed.returncode != 0 or not deck.with_suffix(".frd").is_file():
            raise ValueError("The tiny CalculiX verification solve did not finish; inspect its saved log.")
        scipy_result = _scipy_tetrahedron()
        import scipy
        import numpy
        solver_version = re.search(r"CalculiX Version\s+([^,\s]+)", completed.stdout)
        local = simulation.view(folder, "independent_tetra", 0)
        if local["status"] != "FIELDS_AVAILABLE" or set(local["fields"]) != {"displacement", "von_mises"}:
            raise ValueError("The verification solve has no complete displacement/stress fields.")
        ids = local["mesh"]["node_ids"]
        vectors = local["fields"]["displacement"]["vectors"]
        stresses = local["fields"]["von_mises"]["values"]
        metrics = []
        for index, node_id in enumerate(ids):
            for component, axis in enumerate("xyz"):
                expected = scipy_result["displacement_vectors"][node_id - 1][component]
                actual = vectors[index * 3 + component]
                allowed = max(1e-9, abs(expected) * 1e-4)
                metrics.append({"metric": "displacement_" + axis, "node_id": node_id, "unit": "mm",
                    "scipy": expected, "calculix": actual, "absolute_difference": abs(actual - expected),
                    "allowed_difference": allowed, "agrees": abs(actual - expected) <= allowed})
            expected = scipy_result["von_mises_MPa"]; actual = stresses[index]
            allowed = max(1e-3, abs(expected) * 1e-4)
            metrics.append({"metric": "nodal_von_mises", "node_id": node_id, "unit": "MPa", "scipy": expected,
                "calculix": actual, "absolute_difference": abs(actual - expected), "allowed_difference": allowed,
                "agrees": abs(actual - expected) <= allowed})
        report = {"status": "AGREES" if all(item["agrees"] for item in metrics) else "DIFFERS",
            "created_at": _now(), "verification_only": True, "engineering_approval": False,
            "title": "Independent four-node tetrahedron solver verification",
            "solvers": ["Independent Python/SciPy constant-strain tetrahedron assembly", "CalculiX"],
            "versions": {"scipy": scipy.__version__, "numpy": numpy.__version__,
                "calculix": solver_version[1] if solver_version else "UNKNOWN"},
            "implementation_sha256": _digest(Path(__file__)),
            "setup": {"nodes": [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], "node_ids": [1, 2, 3, 4],
                "element": "C3D4", "youngs_modulus_MPa": 210000, "poissons_ratio": .3,
                "fixed_nodes_all_translations": [1, 2, 3], "load": {"node_id": 4, "vector_N": [0, 0, 100]}},
            "metrics": metrics, "scipy_result": scipy_result, "deck_sha256": _digest(deck),
            "result_sha256": _digest(deck.with_suffix(".frd")), "calculix_executable_sha256": _digest(Path(executable)),
            "files": {"deck": deck.relative_to(run).as_posix(), "result": deck.with_suffix(".frd").relative_to(run).as_posix(),
                "log": (folder / "calculix.log").relative_to(run).as_posix()},
            "limitations": ["This small numerical verification case is not a solve, validation or confirmation of the user's part.",
                "It checks one linear isotropic constant-strain tetrahedron, not contacts, plasticity, dynamics or mesh convergence.",
                "The independent solver implementation uses SciPy's linear algebra; the common mathematical formulation is not independent physical evidence."]}
        _write(folder / "report.json", report)
        report["report_file"] = (folder / "report.json").relative_to(run).as_posix()
        _write(run / "solver_exchange/verification-benchmark.json", report)
        return report
    finally:
        _benchmark_lock.release()
