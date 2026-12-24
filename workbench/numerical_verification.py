"""Read-only equilibrium checks and isolated, bounded mesh-convergence jobs.

RF is CalculiX external nodal force: applied nodal load plus reaction. Only
independent SPC directions are summed; known CLOAD at those directions is
subtracted. Body loads, MPC/rigid couplings and ambiguous load histories are
rejected instead of receiving a fabricated balance result.

References:
https://www.feacluster.com/CalculiX/ccx_2.18/doc/ccx/node305.html
https://feacluster.com/CalculiX/ccx_2.18/doc/ccx/node201.html
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid

from workbench import simulation_view as sim

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "numerical_verification"
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXCEEDED", "TIMED_OUT", "STALE"}
DEFAULTS = {"mesh_sizes_mm": [12., 10., 9.], "relative_tolerance": .05,
            "max_nodes": 6000, "max_elements": 12000, "max_dof": 18000,
            "memory_budget_mb": 512, "timeout_s": 120}
_lock = threading.RLock()
_processes: dict[str, subprocess.Popen] = {}
_launching: dict[str, str] = {}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _entry(run, case_id):
    if not isinstance(case_id, str) or not sim.SAFE.fullmatch(case_id) or case_id.startswith("."):
        raise ValueError("Choose a saved simulation case.")
    value = next((item for item in sim._case_entries(run) if item["id"] == case_id), None)
    if value is None:
        raise ValueError("Choose a saved simulation case.")
    return value


def _input_files(run, case_id):
    entry = _entry(run, case_id)
    return entry, sim._input_files(run / entry["deck"], run)


def _unavailable(reason, **extra):
    return {"status": "NOT_AVAILABLE", "reason": reason, "unit": "N",
            "tolerance_relative": .01, "tolerance_absolute_N": .1,
            "assumptions": ["Translational force balance only; moment balance is not evaluated.",
                            "RF includes applied nodal loads; known support-node CLOAD is subtracted."], **extra}


def _deck_cards(files):
    return [line.strip() for path, _ in files for line in path.read_text(encoding="utf-8").splitlines()
            if line.lstrip().startswith("*") and not line.lstrip().startswith("**")]


def _force_frames(path):
    """Read complete ASCII FORC/RF frames without modifying the visual reader."""
    frames, frame, block, components, rows, ended = [], None, None, [], {}, False
    with path.open("rb") as stream:
        while raw := stream.readline(16384):
            if b"\x00" in raw or (len(raw) == 16384 and not raw.endswith(b"\n")):
                raise ValueError("Reaction output is binary or malformed.")
            line = raw.decode("ascii")
            stripped = line.strip()
            if stripped == "9999":
                ended = True
            if stripped.startswith("100C"):
                if block:
                    raise ValueError("Incomplete reaction result block.")
                frame = sim._frame_header(line)
            elif line[1:3] == "-4":
                block = line[5:13].strip().upper()
                components, rows = [], {}
            elif block in {"FORC", "RF"} and line[1:3] == "-5":
                components.append(line[5:13].strip().upper())
            elif block in {"FORC", "RF"} and line[1:3] == "-1":
                node, values = sim._nodal_line(line)
                if len(values) < 3 or node in rows:
                    raise ValueError("Incomplete or repeated reaction node.")
                rows[node] = values[:3]
            elif line[1:3] == "-3" and block:
                if block in {"FORC", "RF"}:
                    if not frame or len(rows) != frame["declared_nodes"]:
                        raise ValueError("Reaction field record count does not match its header.")
                    if components[:3] not in (["F1", "F2", "F3"], ["FX", "FY", "FZ"]):
                        raise ValueError("Reaction force component ordering is unknown.")
                    frames.append({**frame, "rows": rows, "source": "FRD FORC (RF)"})
                block = None
    if not ended or block:
        raise ValueError("Reaction result file is incomplete.")
    return frames


def _dat_forces(path):
    """Read explicit node RF print tables, preserving each table's load time."""
    tables, rows, value, collecting = [], {}, None, False
    # The documented RF table is 'forces (fx,fy,fz)'. RR/reaction-only formats
    # are deliberately not inferred from a similar-looking table heading.
    header = re.compile(r"^\s*forces\s*\(\s*fx\s*,\s*fy\s*,\s*fz\s*\).*?\btime\s+([+\-\d.EeDd]+)", re.I)
    def finish():
        if rows:
            tables.append({"step": 1, "value": value, "rows": dict(rows), "source": "DAT RF nodal print table"})
    with path.open(encoding="ascii", errors="strict") as stream:
        for line in stream:
            match = header.match(line)
            if match:
                finish(); rows, collecting = {}, True
                value = float(match[1].replace("D", "E"))
                continue
            if not collecting:
                continue
            tokens = line.split()
            if len(tokens) == 4 and tokens[0].isdigit():
                node = int(tokens[0])
                if node in rows:
                    raise ValueError("Repeated support node in the RF table.")
                rows[node] = sim._finite([float(item.replace("D", "E")) for item in tokens[1:]])
            elif rows and line.strip():
                finish(); rows, collecting = {}, False
    finish()
    return tables


def reaction_balance(run: Path, case_id: str):
    run = Path(run).resolve()
    entry, files = _input_files(run, case_id)
    if entry.get("analysis_type") != "linear_static":
        return _unavailable("Automatic force balance currently supports linear static cases only.")
    cards = _deck_cards(files)
    prohibited = ("*RIGID BODY", "*EQUATION", "*MPC", "*COUPLING", "*TRANSFORM", "*CONTACT", "*TIE", "*AMPLITUDE", "*DYNAMIC", "*FREQUENCY", "*TEMPERATURE", "*PRE-TENSION")
    if any(any(card.upper().startswith(prefix) for prefix in prohibited) for card in cards):
        return _unavailable("Couplings, transformed coordinates, contact, amplitudes or non-static contributions make support reactions ambiguous for this automatic check.")
    if sum(card.partition(",")[0].upper() == "*STEP" for card in cards) != 1:
        return _unavailable("Multiple or unspecified load steps require an explicit load-history mapping before force balance can be verified.")
    if sum(card.partition(",")[0].upper() == "*STATIC" for card in cards) != 1:
        return _unavailable("A single verified static load step is required.")
    if sum(card.partition(",")[0].upper() == "*CLOAD" for card in cards) != 1 or any(card.upper().startswith("*BOUNDARY") and "OP=NEW" in card.upper().replace(" ","") for card in cards):
        return _unavailable("Multiple load blocks or replacement boundary histories need an explicit history mapping.")
    all_text = "\n".join(path.read_text(encoding="utf-8") for path, _ in files)
    static = re.search(r"(?im)^\*STATIC[^\n]*\n([^*\n]*)",all_text)
    if static and static[1].strip():
        controls = [item.strip() for item in static[1].split(",")]
        if len(controls) > 1 and controls[1] and not math.isclose(float(controls[1]),1.,abs_tol=1e-9):
            return _unavailable("A non-default static step duration needs an explicit end-time mapping.")
    if any(item["distributed"] for _, item in files):
        return _unavailable("Distributed/body loads are present and their consistent nodal resultant has not been independently integrated.")
    for _, item in files:
        for _step, values in item["boundaries"]:
            if len(values) > 3 and float(values[3]) != 0:
                return _unavailable("Nonzero prescribed displacement reactions need a work-consistent check.")
        for _step, _op, values in item["loads"]:
            if len(values) > 1 and int(values[1]) not in (1, 2, 3):
                return _unavailable("Applied rotational loads are not included in this translational balance check.")
    boundary = sim._markers(files)
    if not boundary["fixed"] or not boundary["loads"]:
        return _unavailable("Independent supports and nonzero point loads are required.")
    fixed = {item["node_id"]: [dof for dof in item["dofs"] if 1 <= dof <= 3] for item in boundary["fixed"]}
    if any(not dofs for dofs in fixed.values()):
        return _unavailable("Only independent translational support directions are supported.")
    source, evidence, error = sim._result_source(run, entry, files)
    frames = []
    complete_frd = False
    try:
        if error:
            return _unavailable(error)
        if source:
            if not evidence and source.stat().st_mtime_ns < max(path.stat().st_mtime_ns for path, _ in files):
                return _unavailable("Reaction output predates the current deck or mesh.")
            frames = _force_frames(source)
            complete_frd = True
        if not frames:
            source, evidence, error = sim._result_source(run, entry, files, suffix=".dat")
            if error:
                return _unavailable(error)
            if source:
                if not evidence and not complete_frd:
                    return _unavailable("DAT-only output needs a current completed solver-evidence record.")
                if not evidence and source.stat().st_mtime_ns < max(path.stat().st_mtime_ns for path, _ in files):
                    return _unavailable("Reaction output predates the current deck or mesh.")
                text = "\n".join(path.read_text(encoding="utf-8") for path, _ in files)
                if not re.search(r"(?im)^\*NODE PRINT[^\n]*\n(?:[^*\n]*\bRF\b[^\n]*\n)", text):
                    return _unavailable("No explicit RF node-print request can be verified for the saved DAT output.")
                frames = _dat_forces(source)
        # The first default static step has period1 only when not overridden.
        # A fully reached end-time1 is required; partial increments are not
        # balanced against the complete prescribed load.
        usable = [frame for frame in frames if frame["step"] == 1 and math.isclose(frame["value"], 1., rel_tol=0, abs_tol=1e-6)]
        if not usable:
            return _unavailable("No complete RF/FORC output at the verified full-load step is available.")
        selected = usable[-1]
        if any(node not in selected["rows"] for node in fixed):
            return _unavailable("RF output does not include every independently constrained support node.")
        applied_by_node = {item["node_id"]: item["vector"] for item in boundary["loads"]}
        applied = [sum(vector[dof] for vector in applied_by_node.values()) for dof in range(3)]
        reaction = [0., 0., 0.]
        for node, dofs in fixed.items():
            for dof in dofs:
                reaction[dof-1] += selected["rows"][node][dof-1] - applied_by_node.get(node, [0., 0., 0.])[dof-1]
        residual = [a+r for a, r in zip(applied, reaction)]
        reference = sum(math.hypot(*vector) for vector in applied_by_node.values())
        norm = math.hypot(*residual)
        relative = norm / reference if reference else None
        limit = .1 + .01*reference
        result = _unavailable("")
        result.update(status="PASS" if norm <= limit else "FAIL", reason="Translational resultant is within tolerance." if norm <= limit else "Applied forces and support reactions do not balance within tolerance.",
                      applied_N=applied, reaction_N=reaction, residual_N=residual, residual_norm_N=norm,
                      relative_error=relative, acceptance_limit_N=limit, source=selected["source"],
                      frame={"step": 1, "value": selected["value"]},
                      provenance={"file": source.relative_to(run).as_posix(), "sha256": sim._digest(*sim._signature(source)), "evidence": evidence})
        return result
    except (ValueError, OSError, UnicodeError, ArithmeticError) as error:
        return _unavailable(str(error))


def capability(run, case_id):
    entry = _entry(run, case_id)
    try:
        from modules.downstream.common import source
        project, artifact = source(run)
        screen = project.spec.screening.stress_case
        manifest = _read(Path(run)/"m8_cae/deck_manifest.json", {})
        if manifest.get("concept_id") and manifest["concept_id"] != artifact.parameters.concept_id:
            return {"supported": False, "reason": "The screening selection and current simulation mesh use different concepts.", "screening_case": screen}
        if case_id != screen or entry.get("analysis_type") != "linear_static":
            return {"supported": False, "reason": "This bounded convergence worker verifies the project's linear M5 screening case only.", "screening_case": screen}
        return {"supported": True, "screening_case": screen, "reason": "Three fresh C3D10 screening meshes; CPU SciPy/Gmsh; never a release-validation result.", "defaults": DEFAULTS}
    except (ValueError, OSError, KeyError) as error:
        return {"supported": False, "reason": str(error), "screening_case": None}


def _source_inputs(run, case_id):
    from modules.downstream.common import source
    project, artifact = source(run)
    _, files = _input_files(run, case_id)
    paths = {path for path, _ in files}
    paths.update(path for path in project.input_files() if path.is_file())
    paths.update({Path(artifact.step_path), Path(artifact.step_path).with_name(artifact.parameters.concept_id+"_metadata.json"),
                  Path(__file__), ROOT/"modules/m5_screening/coarse_fea.py", ROOT/"modules/m8_cae_prep/couplings.py", ROOT/"core/project.py"})
    values = {}
    for path in sorted(paths):
        with path.open("rb") as stream:
            values[str(path.resolve())] = hashlib.file_digest(stream,"sha256").hexdigest()
    return values


def _options(options):
    options = options or {}
    if not isinstance(options, dict) or set(options)-set(DEFAULTS):
        raise ValueError("Unknown convergence settings.")
    result = {**DEFAULTS, **options}
    sizes = result["mesh_sizes_mm"]
    if not isinstance(sizes, list) or len(sizes) != 3 or any(isinstance(x, bool) or not isinstance(x, (int,float)) or not math.isfinite(x) or not 3 <= x <= 30 for x in sizes) or not sizes[0] > sizes[1] > sizes[2]:
        raise ValueError("Choose exactly three decreasing mesh lengths between 3 and30 mm.")
    if not isinstance(result["relative_tolerance"], (int,float)) or isinstance(result["relative_tolerance"], bool) or not math.isfinite(result["relative_tolerance"]) or not .001 <= result["relative_tolerance"] <= .2:
        raise ValueError("Convergence relative tolerance must be between0.001 and0.2.")
    for key, low, high in (("max_nodes",100,10000),("max_elements",100,20000),("max_dof",300,30000),("memory_budget_mb",128,1024),("timeout_s",10,300)):
        if isinstance(result[key],bool) or not isinstance(result[key],int) or not low <= result[key] <= high:
            raise ValueError(f"{key} must be an integer between{low} and{high}.")
    return result


def _job_dir(run, job_id):
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise ValueError("Invalid numerical verification job.")
    return sim._inside(Path(run)/FOLDER/job_id, Path(run))


def _owned_process(job):
    process = _processes.get(job.get("id", ""))
    if process is not None:
        return process if process.poll() is None else None
    try:
        import psutil
        process = psutil.Process(int(job["pid"]))
        command = process.cmdline()
        if "workbench.numerical_verification" in command and job["id"] in command:
            return process
    except Exception:
        pass
    return None


def status(run: Path, case_id=None):
    run = Path(run).resolve()
    latest = _read(run/FOLDER/"latest.json", {})
    if not latest.get("id"):
        return {"status":"NOT_RUN", "job":None, "report":None, "current":False}
    directory = _job_dir(run, latest["id"])
    job = _read(directory/"job.json", {})
    if case_id and job.get("case_id") != case_id:
        return {"status":"NOT_RUN", "job":None, "report":None, "current":False}
    if job.get("status") == "RUNNING" and job.get("id") not in _launching and _owned_process(job) is None:
        # A worker may publish its terminal record just before this process check.
        job = _read(directory/"job.json", job)
        if job.get("status") == "RUNNING":
            job.update(status="FAILED", finished_at=_now(), reason="The isolated worker exited without a completion record.")
            _write(directory/"job.json", job)
    report = _read(directory/"report.json")
    current = False
    try:
        current = job.get("source_inputs") == _source_inputs(run, job["case_id"])
    except (OSError, ValueError, KeyError):
        pass
    return {"status":job.get("status","NOT_RUN") if current else "STALE", "job":job, "report":report, "current":current}


def inspect(run: Path, case_id: str):
    run = Path(run).resolve()
    convergence = status(run, case_id)
    convergence["capability"] = capability(run, case_id)
    return {"run":run.name,"case_id":case_id,"reaction_balance":reaction_balance(run,case_id),"convergence":convergence}


def start(run: Path, case_id: str, options=None):
    run = Path(run).resolve()
    options = _options(options)
    supported = capability(run,case_id)
    if not supported["supported"]:
        raise ValueError(supported["reason"])
    with _lock:
        for previous in _processes.values():
            if previous.poll() is None:
                raise ValueError("A numerical verification worker is already running.")
        if active_jobs():
            raise ValueError("A numerical verification worker is already running.")
        previous = status(run)
        if (previous.get("job") or {}).get("status") == "RUNNING":
            raise ValueError("A numerical verification worker is already running for this source run.")
        job_id = uuid.uuid4().hex
        directory = _job_dir(run,job_id)
        job = {"id":job_id,"case_id":case_id,"run":run.name,"status":"RUNNING","phase":"Starting isolated worker",
               "started_at":_now(),"options":options,"source_inputs":_source_inputs(run,case_id),"pid":None,
               "scope":"SCREENING_ONLY","backend":"CPU Gmsh/SciPy","levels_completed":0}
        _launching[job_id] = str(run)
        _write(directory/"job.json",job)
        _write(run/FOLDER/"latest.json",{"id":job_id})
        try:
            with (directory/"worker.log").open("w",encoding="utf-8") as log:
                process = subprocess.Popen([sys.executable,"-u","-m","workbench.numerical_verification","--worker",str(run),job_id],
                    cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                    env={**os.environ,"OMP_NUM_THREADS":"1","MKL_NUM_THREADS":"1","OPENBLAS_NUM_THREADS":"1"},
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            _processes[job_id] = process
            # Only the child writes its PID and subsequent status. A parent
            # read/modify/write here could overwrite a fast child's completion.
            return {**_read(directory/"job.json",job), "pid":process.pid}
        except OSError as error:
            job.update(status="FAILED",reason=str(error),finished_at=_now())
            _write(directory/"job.json",job)
            raise
        finally:
            _launching.pop(job_id,None)


def active_jobs():
    """Return only live owned workers (or this process's in-progress launches)."""
    active = [{"id":job_id,"run":Path(run).name,"status":"RUNNING"} for job_id,run in list(_launching.items())]
    seen = {item["id"] for item in active}
    # Persisted records allow the API to recognize a child that outlived a
    # server restart. PID reuse cannot grant ownership: command and job ID must
    # match the numerical worker invocation.
    for latest_path in (ROOT/"runs").glob("*/"+FOLDER+"/latest.json"):
        latest = _read(latest_path,{})
        job_id = latest.get("id","")
        if job_id in seen or not re.fullmatch(r"[a-f0-9]{32}",job_id):
            continue
        job = _read(latest_path.parent/job_id/"job.json",{})
        if job.get("status")=="RUNNING" and _owned_process(job) is not None:
            active.append({"id":job_id,"run":job.get("run",latest_path.parents[1].name),"status":"RUNNING"})
            seen.add(job_id)
    for job_id,process in list(_processes.items()):
        if job_id not in seen and process.poll() is None:
            active.append({"id":job_id,"run":None,"status":"RUNNING"})
    return active


def cancel(run: Path, case_id=None):
    run = Path(run).resolve()
    with _lock:
        value = status(run,case_id)
        job = value.get("job")
        if not job or job.get("status") != "RUNNING":
            return value
        directory = _job_dir(run,job["id"])
        (directory/"cancel.request").write_text(_now())
        process = _owned_process(job)
        if process:
            process.terminate()
            try:
                process.wait(timeout=5)
            except Exception:
                process.kill()
        job = _read(directory/"job.json",job)
        if job.get("status") == "RUNNING":
            job.update(status="CANCELLED",reason="Cancelled by the user.",finished_at=_now())
            _write(directory/"job.json",job)
        return status(run,case_id)


class BudgetExceeded(RuntimeError):
    pass


def _compare(levels, tolerance):
    comparisons = []
    for index in range(1,len(levels)):
        previous, fine = levels[index-1]["metrics"],levels[index]["metrics"]
        changes = {name:abs(fine[name]-value)/max(abs(fine[name]),1e-12) for name,value in previous.items() if value is not None and fine.get(name) is not None}
        coarse_level,fine_level=levels[index-1],levels[index]
        refined=(fine_level.get("element_count",0)>1.05*coarse_level.get("element_count",0)
                 and fine_level.get("node_count",0)>coarse_level.get("node_count",0)
                 and fine_level.get("mesh_sha256") != coarse_level.get("mesh_sha256")
                 and fine_level.get("effective_h_mm",math.inf)<coarse_level.get("effective_h_mm",0))
        comparisons.append({"from_level":index-1,"to_level":index,"relative_changes":changes,
                            "effective_refinement":refined,
                            "reason":"Distinct finer mesh." if refined else "Nominal length changes did not produce sufficient verified mesh refinement.",
                            "within_tolerance":refined and bool(changes) and all(value <= tolerance for value in changes.values())})
    return comparisons


def _run_worker(run,job_id):
    run = Path(run).resolve(); directory = _job_dir(run,job_id)
    job = _read(directory/"job.json")
    if not job or job.get("status") != "RUNNING":
        return
    options = _options(job["options"])
    job["pid"] = os.getpid()
    _write(directory/"job.json",job)
    state_lock = threading.RLock(); done = threading.Event()
    levels = []
    def update(**values):
        with state_lock:
            job.update(values);_write(directory/"job.json",job)
    def guard():
        import psutil
        process=psutil.Process()
        started=time.monotonic()
        while not done.wait(.5):
            reason, state = None, None
            if (directory/"cancel.request").exists():
                reason,state="Cancelled by the user.","CANCELLED"
            elif time.monotonic()-started > options["timeout_s"]:
                reason,state="The isolated worker exceeded its wall-clock budget.","TIMED_OUT"
            elif max(process.memory_info().rss,getattr(process.memory_info(),"peak_wset",0)) > options["memory_budget_mb"]*1024**2:
                reason,state="The isolated worker exceeded its resident-memory budget.","BUDGET_EXCEEDED"
            if state:
                update(status=state,reason=reason,finished_at=_now())
                os._exit(124)
    watcher=threading.Thread(target=guard,daemon=True);watcher.start()
    try:
        import psutil
        from modules.downstream.common import source
        from modules.m5_screening import coarse_fea as coarse
        project,artifact=source(run)
        if job["source_inputs"] != _source_inputs(run,job["case_id"]):
            update(status="STALE",reason="Source inputs changed before the worker started.",finished_at=_now());return
        if psutil.virtual_memory().available < (2*options["memory_budget_mb"]+256)*1024**2:
            raise BudgetExceeded("Insufficient currently available memory for the requested bounded screening job.")
        original_mesh=coarse._mesh_c3d10
        for index,size in enumerate(options["mesh_sizes_mm"]):
            if (directory/"cancel.request").exists():
                update(status="CANCELLED",finished_at=_now());return
            update(phase=f"Meshing level{index+1}/3 at{size:g} mm",level=index)
            coords,conn,coupled=original_mesh(artifact,project,char_len=size)
            nodes,elements=len(coords),len(conn);dof=3*nodes+6
            corner=coords[conn[:,:4]]
            edge_lengths=[coarse.np.linalg.norm(corner[:,a]-corner[:,b],axis=1) for a,b in ((0,1),(0,2),(0,3),(1,2),(1,3),(2,3))]
            effective_h=float(coarse.np.mean(coarse.np.concatenate(edge_lengths)))
            mesh_hash=hashlib.sha256(coords.tobytes()+conn.tobytes()).hexdigest()
            del corner,edge_lengths
            baseline=psutil.Process().memory_info().rss/1024**2
            memory=psutil.Process().memory_info()
            peak=max(memory.rss,getattr(memory,"peak_wset",memory.rss))/1024**2
            job["peak_rss_mb"]=max(job.get("peak_rss_mb",0),peak)
            estimated=baseline+128+.05*elements+.005*nodes
            update(mesh={"mesh_size_mm":size,"node_count":nodes,"element_count":elements,"dof":dof,
                         "baseline_rss_mb":baseline,"estimated_peak_mb":estimated})
            if nodes>options["max_nodes"] or elements>options["max_elements"] or dof>options["max_dof"] or estimated>options["memory_budget_mb"]:
                raise BudgetExceeded(f"Level{index+1} exceeds the pre-assembly budget: {nodes}nodes,{elements}elements,{dof}DOFs,estimated peak{estimated:.0f}MiB.")
            if job["source_inputs"] != _source_inputs(run,job["case_id"]):
                update(status="STALE",reason="Source inputs changed during refinement.",finished_at=_now());return
            # This replacement exists only in this isolated worker. The exact
            # existing solver consumes this prechecked mesh without remeshing;
            # no shared web-server module or numerical algorithm is modified.
            coarse._mesh_c3d10=lambda *_args,**_kwargs:(coords,conn,coupled)
            update(phase=f"Solving screening level{index+1}/3 on CPU")
            stress,frequency,kz,kx,method=coarse.run_coarse_c3d10_fea(artifact,project,mesh_size_mm=size)
            memory=psutil.Process().memory_info()
            peak=max(memory.rss,getattr(memory,"peak_wset",memory.rss))/1024**2
            update(peak_rss_mb=max(job.get("peak_rss_mb",0),peak))
            if peak > options["memory_budget_mb"]:
                raise BudgetExceeded("The observed process memory peak exceeded the configured budget.")
            metrics={"stress_p99_5_MPa":stress,"kx_kN_mm":kx,"kz_kN_mm":kz,"frequency_Hz":frequency}
            if any(value is not None and (not math.isfinite(value) or value <= 0) for value in metrics.values()):
                raise ValueError("Screening returned a non-finite or nonpositive response.")
            levels.append({"mesh_size_mm":size,"node_count":nodes,"element_count":elements,"dof":dof,"metrics":metrics,"method":method,"estimated_peak_mb":estimated,
                           "effective_h_mm":effective_h,"mesh_sha256":mesh_hash,"observed_peak_rss_mb":job["peak_rss_mb"]})
            report={"scope":"SCREENING_ONLY","not_approval":True,"case_id":job["case_id"],"levels":levels,
                    "comparisons":_compare(levels,options["relative_tolerance"]),"tolerance_relative":options["relative_tolerance"],"converged":False,
                    "source_inputs":job["source_inputs"],"backend":"CPU Gmsh/SciPy",
                    "limitations":["Linear-elastic M5 screening, not the full M8 solver or a validated physical model.","Three meshes compare successive response changes; no Richardson/GCI estimate is claimed."]}
            _write(directory/"report.json",report)
            update(levels_completed=len(levels))
            del coords,conn,coupled
        report["converged"]=len(levels)==3 and all(item["within_tolerance"] for item in report["comparisons"])
        report["observed_peak_rss_mb"]=job.get("peak_rss_mb")
        report["finished_at"]=_now();_write(directory/"report.json",report)
        update(status="COMPLETED",phase="Screening comparison complete",finished_at=_now())
    except BudgetExceeded as error:
        update(status="BUDGET_EXCEEDED",reason=str(error),finished_at=_now())
    except Exception as error:
        update(status="FAILED",reason=f"{type(error).__name__}: {error}",finished_at=_now())
        import traceback
        traceback.print_exc()
    finally:
        done.set()


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--worker",nargs=2,metavar=("RUN","JOB"),required=True)
    arguments=parser.parse_args()
    _run_worker(*arguments.worker)
