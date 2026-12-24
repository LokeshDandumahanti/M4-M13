"""CalculiX (ccx) runner and .dat/.frd output parser for M5/M8."""

from __future__ import annotations

import functools
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from threading import Event
from pydantic import BaseModel, Field

from core.compat_1_0 import legacy_probes
from core.probes import loaded_set, read_probe
from schemas.pipeline import AcceptanceCheck, Probe


class CcxRunResult(BaseModel):
    job_name: str
    ccx_available: bool
    return_code: int | None = None
    completed: bool = False
    execution_status: str = ""
    material_status: str = "UNKNOWN"
    engineering_validity: str = "NOT_ASSESSED"
    eigenvalues_hz: list[float] = Field(default_factory=list)
    max_displacement_mm: float | None = None
    displacement_vector_mm: tuple[float, float, float] | None = None
    residual_displacement_mm: float | None = None
    max_von_mises_MPa: float | None = None
    max_plastic_strain: float | None = None
    acceptance_status: str = "NOT_EVALUATED"
    acceptance_results: list[dict] = Field(default_factory=list)
    message: str = ""


LOCAL_TOOLS = Path(__file__).resolve().parents[2] / ".tools"
THREAD_VARIABLES = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "CCX_NPROC_STIFFNESS",
                    "CCX_NPROC_EQUATION_SOLVER", "CCX_NPROC_RESULTS")


def find_ccx_binary() -> str | None:
    """Locate ccx via CCX_BIN, then PATH, then the build installed by scripts.setup_calculix."""
    found = os.environ.get("CCX_BIN") or shutil.which("ccx")
    if found:
        return found
    local = sorted(LOCAL_TOOLS.glob("calculix-*/ccx_i4.exe"))
    return str(local[-1]) if local else None


@functools.cache
def physical_core_count() -> int:
    """Count physical cores. Hyper-threads slow CalculiX's MKL and PaStiX solvers down."""
    logical = max(1, os.cpu_count() or 1)
    try:
        if sys.platform == "win32":
            output = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_Processor | Measure-Object NumberOfCores -Sum).Sum"],
                capture_output=True, text=True, timeout=20, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            cores = int(output.strip())
        else:
            text = Path("/proc/cpuinfo").read_text(encoding="utf-8")
            pairs, physical, core = set(), None, None
            for line in text.splitlines() + [""]:
                key, _, value = line.partition(":")
                if key.strip() == "physical id":
                    physical = value.strip()
                elif key.strip() == "core id":
                    core = value.strip()
                elif not line.strip() and core is not None:
                    pairs.add((physical, core))
                    physical = core = None
            cores = len(pairs)
    except (OSError, ValueError, subprocess.SubprocessError):
        return logical
    return min(cores, logical) if cores > 0 else logical


def solver_environment() -> dict[str, str]:
    """Use one thread per physical core unless the caller already chose thread counts."""
    env = os.environ.copy()
    threads = str(physical_core_count())
    for name in THREAD_VARIABLES:
        env.setdefault(name, threads)
    return env


def parse_ccx_dat(dat_path: Path) -> tuple[list[float], tuple[float, float, float] | None, float | None, float | None]:
    """Extract modal frequencies, reference displacement, stress, and PEEQ from .dat output."""
    if not dat_path.exists():
        return [], None, None, None
    return _parse_ccx_text(dat_path.read_text(encoding="utf-8", errors="ignore"))


# The loaded reference node's set, whichever interface carries the load.
LOADED_REF = r"NSET_(?!\w*(?:UNLOAD|SEATED)_REF\b)\w+_REF"
UNLOAD_REF = r"NSET_\w+_UNLOAD_REF"
SEATED_REF = r"NSET_\w+_SEATED_REF"


def _reference_displacements(text: str, set_pattern: str):
    number = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EeDd][+-]?\d+)?"
    row = re.compile(rf"^\s*\d+[ \t]+({number})[ \t]+({number})[ \t]+({number})[ \t]*$", re.MULTILINE)
    heading = rf"(?im)^[ \t]*displacements[^\n]*\bfor set {set_pattern}\b[^\n]*(?:\n|\Z)"
    for match in re.finditer(heading, text):
        first_row = row.match(text, match.end())
        if first_row:
            x, y, z = (float(value.replace("D", "E").replace("d", "e")) for value in first_row.groups())
            yield (x, y, z)


def _parse_ccx_text(text: str, loaded_ref: str = LOADED_REF) -> tuple[list[float], tuple[float, float, float] | None, float | None, float | None]:
    freqs: list[float] = []
    number = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EeDd][+-]?\d+)?"
    # The third real-valued column of the eigenvalue table is cycles/time.
    # Numeric rows outside that table can contain displacements or stresses.
    heading = re.compile(r"^[ \t]*" + r"[ \t]*".join("EIGENVALUEOUTPUT") + r"[ \t]*$",
                         re.IGNORECASE | re.MULTILINE)
    modal_row = re.compile(rf"[ \t]*\d+[ \t]+{number}[ \t]+{number}[ \t]+({number})(?:[ \t]+{number})?[ \t]*")
    for table in heading.finditer(text):
        saw_columns = False
        first_mode = len(freqs)
        for line in text[table.end():].splitlines():
            if not line.strip():
                if len(freqs) > first_mode:
                    break
                continue
            if re.match(r"\s*MODE\s+NO\b", line, re.IGNORECASE):
                saw_columns = True
                continue
            if not saw_columns:
                break
            row = modal_row.fullmatch(line)
            if row:
                freqs.append(round(float(row[1].replace("D", "E").replace("d", "e")), 3))
            elif len(freqs) > first_mode or not re.match(r"\s*(?:REAL PART|[\s(]*RAD/TIME)", line, re.IGNORECASE):
                break
    # Decks request a printed displacement table for the loaded reference
    # node. Parse only the displacement section so frequency and other tables
    # cannot be mistaken for displacement values.
    displacement = max(_reference_displacements(text, loaded_ref),
                       key=lambda vector: sum(value * value for value in vector), default=None)

    # *EL PRINT writes integration-point rows as element, point, followed by
    # six stress components. Use those components to calculate von Mises.
    stress_pattern = re.compile(
        rf"^\s*\d+\s+\d+\s+({number})\s+({number})\s+({number})\s+"
        rf"({number})\s+({number})\s+({number})\s*$", re.MULTILINE
    )
    von_mises: float | None = None
    for row in stress_pattern.finditer(text):
        s1, s2, s3, t12, t13, t23 = (
            float(row.group(i).replace("D", "E").replace("d", "e")) for i in range(1, 7)
        )
        vm = (((s1 - s2) ** 2 + (s2 - s3) ** 2 + (s3 - s1) ** 2
               + 6.0 * (t12**2 + t13**2 + t23**2)) / 2.0) ** 0.5
        von_mises = vm if von_mises is None else max(von_mises, vm)

    peeq_pattern = re.compile(rf"^\s*\d+\s+\d+\s+({number})\s*$", re.MULTILINE)
    peeq: float | None = None
    for section in re.split(r"(?i)equivalent plastic strain", text)[1:]:
        section = re.split(r"\n\s*\n", section, maxsplit=1)[0]
        for row in peeq_pattern.finditer(section):
            value = float(row.group(1).replace("D", "E").replace("d", "e"))
            peeq = value if peeq is None else max(peeq, value)

    return freqs, displacement, von_mises, peeq


def evaluate_acceptance(
    checks: list[AcceptanceCheck],
    *,
    completed: bool,
    frequencies_hz: list[float],
    displacement_mm: tuple[float, float, float] | None,
    max_von_mises_MPa: float | None,
    force_vector_N: tuple[float, float, float] | None,
    residual_displacement_mm: float | None = None,
    max_plastic_strain: float | None = None,
    probes: list[Probe] | None = None,
) -> tuple[str, list[dict]]:
    """Evaluate only explicitly configured criteria whose output was captured."""
    if not checks:
        return "NOT_CONFIGURED", []
    if not completed:
        return "NOT_EVALUATED", []

    results: list[dict] = []
    names = {probe.name: probe for probe in (legacy_probes() if probes is None else probes)}
    metric_values = {name: read_probe(
        probe, frequencies_hz=frequencies_hz, displacement_mm=displacement_mm, force_vector_N=force_vector_N,
        residual_displacement_mm=residual_displacement_mm, max_von_mises_MPa=max_von_mises_MPa,
        max_plastic_strain=max_plastic_strain) for name, probe in names.items()}

    failed = False
    incomplete = False
    for check in checks:
        value = metric_values.get(check.metric)
        if value is None:
            outcome = "NOT_AVAILABLE"
            incomplete = True
        else:
            passed = {
                "<": value < check.limit,
                "<=": value <= check.limit,
                ">": value > check.limit,
                ">=": value >= check.limit,
            }[check.operator]
            outcome = "PASS" if passed else "FAIL"
            failed |= not passed
        results.append({
            "metric": check.metric,
            "value": value,
            "operator": check.operator,
            "limit": check.limit,
            "unit": check.unit,
            "status": outcome,
        })
    status = "FAIL" if failed else "INCOMPLETE" if incomplete else "PASS"
    return status, results


def _run_logged(command: list[str], cwd: Path, timeout_s: int, cancel: Event, log_path: Path) -> int:
    """Stream solver output to disk and reap the child on cancel or timeout."""
    if cancel.is_set():
        raise InterruptedError("CalculiX cancelled by request.")
    with log_path.open("ab", buffering=0) as output:
        with subprocess.Popen(command, cwd=cwd, stdout=output, stderr=subprocess.STDOUT, env=solver_environment(),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            deadline = time.monotonic() + timeout_s
            while process.poll() is None:
                if cancel.wait(0.25) or time.monotonic() >= deadline:
                    if process.poll() is not None:
                        break
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    if cancel.is_set():
                        raise InterruptedError("CalculiX cancelled by request.")
                    raise subprocess.TimeoutExpired(command, timeout_s)
            return process.returncode


def run_calculix_deck(
    inp_path: Path,
    timeout_s: int | None = None,
    *,
    acceptance_checks: list[AcceptanceCheck] | None = None,
    force_vector_N: tuple[float, float, float] | None = None,
    allow_unvalidated_material: bool = False,
    cancel: Event | None = None,
    log_path: Path | None = None,
    reviewed_working_load: bool = False,
    probes: list[Probe] | None = None,
) -> CcxRunResult:
    """Execute ccx on a solver deck if installed; returns structured status otherwise."""
    job_name = inp_path.stem
    loaded_ref = loaded_set(probes or []) or LOADED_REF
    ccx = find_ccx_binary()
    deck_text = inp_path.read_text(encoding="utf-8", errors="replace")
    has_unload = reviewed_working_load or bool(re.search(rf"(?i)\*NODE PRINT, NSET={UNLOAD_REF}\b", deck_text))
    if timeout_s is None:
        timeout_s = 1000 if has_unload else 120
    fixture_is_idealized = "FIXTURE_MODEL_STATUS: IDEALIZED_RIGID_COUPLINGS" in deck_text
    if reviewed_working_load or "MATERIAL_MODEL_STATUS: VALIDATED" in deck_text:
        material_status = "VALIDATED"
    elif "MATERIAL_MODEL_STATUS: UNVALIDATED" in deck_text:
        material_status = "UNVALIDATED"
    else:
        material_status = "UNKNOWN"
    engineering_validity = (
        "REVIEWED_WORKING_LOAD_ASSEMBLY" if reviewed_working_load
        else "EXPLORATORY_UNVALIDATED_MATERIAL" if material_status != "VALIDATED"
        else "IDEALIZED_FIXTURE_MODEL" if fixture_is_idealized
        else "REQUIRES_ENGINEERING_VALIDATION"
    )
    if material_status != "VALIDATED" and not allow_unvalidated_material:
        return CcxRunResult(
            job_name=job_name,
            ccx_available=bool(ccx),
            material_status=material_status,
            engineering_validity=engineering_validity,
            message=f"Solve blocked: material status is {material_status}. Enable the demo override only for exploratory runs.",
        )

    if not ccx:
        return CcxRunResult(
            job_name=job_name,
            ccx_available=False,
            material_status=material_status,
            engineering_validity=engineering_validity,
            message="CalculiX (ccx) binary not found on PATH or CCX_BIN.",
        )

    started_at = time.time()
    command = [ccx, "-i", job_name]
    try:
        if cancel is not None and log_path is not None:
            if cancel.is_set():
                raise InterruptedError("CalculiX cancelled before solver launch.")
            return_code = _run_logged(command, inp_path.parent, timeout_s, cancel, log_path)
            with log_path.open("rb") as log:
                log.seek(max(0, log_path.stat().st_size - 1000))
                output_tail = log.read().decode("utf-8", errors="replace")
        else:
            proc = subprocess.run(command, cwd=inp_path.parent, capture_output=True, env=solver_environment(),
                                  text=True, timeout=timeout_s, check=False)
            return_code = proc.returncode
            output_tail = "\n".join(filter(None, [proc.stdout, proc.stderr]))[-1000:]
    except InterruptedError as exc:
        return CcxRunResult(job_name=job_name, ccx_available=True, material_status=material_status,
                           engineering_validity=engineering_validity, execution_status="CANCELLED", message=str(exc))
    except subprocess.TimeoutExpired:
        return CcxRunResult(
            job_name=job_name,
            ccx_available=True,
            material_status=material_status,
            engineering_validity=engineering_validity,
            execution_status="TIMED_OUT",
            message=f"CalculiX timed out after {timeout_s} seconds; outputs may be incomplete.",
        )
    frd_path = inp_path.parent / f"{job_name}.frd"
    completed = return_code == 0 and frd_path.is_file() and frd_path.stat().st_mtime >= started_at
    dat_path = inp_path.parent / f"{job_name}.dat"
    data = (dat_path.read_text(encoding="utf-8", errors="ignore")
            if dat_path.exists() and dat_path.stat().st_mtime >= started_at else "")
    steps = list(re.finditer(r"(?im)^[ \t]*S[ \t]*T[ \t]*E[ \t]*P[ \t]+(\d+)[ \t]*$", data))
    step_two = next((step for step in steps if step[1] == "2"), None)
    step_three = next((step for step in steps if step[1] == "3"), None)
    if reviewed_working_load:
        loaded_data = data[step_two.end():step_three.start()] if step_two and step_three else ""
    else:
        loaded_data = data[:step_two.start()] if has_unload and step_two else data
    freqs, displacement, max_vm, max_peeq = _parse_ccx_text(loaded_data, loaded_ref)
    residual = None
    if completed and reviewed_working_load and step_two and step_three:
        seated = list(_reference_displacements(data[:step_two.start()], SEATED_REF))
        loaded = list(_reference_displacements(loaded_data, loaded_ref))
        unloaded = list(_reference_displacements(data[step_three.end():], UNLOAD_REF))
        displacement = tuple(a - b for a, b in zip(loaded[-1], seated[-1])) if seated and loaded else None
        if seated and unloaded:
            residual = sum((a - b) ** 2 for a, b in zip(unloaded[-1], seated[-1])) ** 0.5
    elif completed and not reviewed_working_load and has_unload and step_two:
        for vector in _reference_displacements(data[step_two.end():], UNLOAD_REF):
            residual = sum(value * value for value in vector) ** 0.5
    failure = invalid_solver_response(deck_text, output_tail, displacement, max_vm, freqs,
                                      force_vector_N=force_vector_N) if completed else None
    if failure:
        completed = False
        output_tail += '\n' + failure[1]
    acceptance_status, acceptance_results = evaluate_acceptance(
        acceptance_checks or [],
        completed=completed,
        frequencies_hz=freqs,
        displacement_mm=displacement,
        max_von_mises_MPa=max_vm,
        force_vector_N=force_vector_N,
        residual_displacement_mm=residual,
        max_plastic_strain=max_peeq,
        probes=probes,
    )
    if completed and acceptance_status in {"PASS", "FAIL"} and engineering_validity != "RELEASE_VALIDATED":
        acceptance_status = (
            "EXPLORATORY_ONLY" if material_status != "VALIDATED"
            else "ENGINEERING_REVIEW_REQUIRED"
        )
    return CcxRunResult(
        job_name=job_name,
        ccx_available=True,
        return_code=return_code,
        material_status=material_status,
        engineering_validity=engineering_validity,
        completed=completed,
        execution_status=failure[0] if failure else ('COMPLETED' if completed else 'FAILED'),
        eigenvalues_hz=freqs,
        max_displacement_mm=(
            round(sum(v * v for v in displacement) ** 0.5, 6) if displacement else None
        ),
        displacement_vector_mm=displacement,
        residual_displacement_mm=residual,
        max_von_mises_MPa=round(max_vm, 3) if max_vm is not None else None,
        max_plastic_strain=max_peeq,
        acceptance_status=acceptance_status,
        acceptance_results=acceptance_results,
        message=output_tail,
    )


def invalid_solver_response(deck_text, log_text, displacement, stress, frequencies, *, force_vector_N=None):
    """Reject unusable responses even when a solver exits zero and leaves a fresh FRD.

    Modal cases, preload-only steps and genuinely unloaded decks must not be
    rejected merely because their reported static response is zero.
    """
    lower=log_text.lower()
    if any(token in lower for token in ('out of memory','not enough memory','memory allocation failed','cannot allocate memory')):
        return ('MEMORY_EXHAUSTED','Solver output reports a memory failure; the apparent result is not usable.')
    values=[*(displacement or ()),*frequencies, *([stress] if stress is not None else [])]
    if any(not math.isfinite(float(value)) for value in values):
        return ('INVALID_OUTPUT','Solver output contains non-finite response values.')
    if re.search(r'(?im)^\s*\*FREQUENCY\b',deck_text):
        return None
    loaded=bool(force_vector_N and any(abs(value)>0 for value in force_vector_N))
    section=''
    for line in deck_text.splitlines():
        line=line.strip()
        if line.startswith('**') or not line:continue
        if line.startswith('*'):
            section=line.split(',')[0].upper()
        elif section in {'*CLOAD','*DLOAD'}:
            try:loaded |= abs(float(line.split(',')[2].replace('D','E')))>0
            except (ValueError,IndexError):pass
    if loaded and displacement is not None and stress is not None and all(value==0 for value in displacement) and stress==0:
        return ('INVALID_ZERO_RESULT','Nonzero static load produced zero displacement and zero stress. Check solver memory, constraints and load application; this result cannot pass.')
    return None

