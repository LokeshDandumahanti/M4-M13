"""M9 to M13 page of the workbench: results of a run and background jobs that run one module on it."""

from __future__ import annotations

import json
import threading
import traceback
import hashlib
import shutil
import uuid
import os
from datetime import datetime, timezone
from pathlib import Path

from core.project import run_project
from scripts.requirement_status import collect, markdown

ROOT = Path(__file__).resolve().parents[1]
STUDIES = ROOT / "studies"
JOBS = "downstream_jobs.json"
FOLDERS = {"M10": "m10_optimisation", "M11": "m11_dfm", "M12": "m12_dfa", "M13": "m13_tolerancing"}
REPORTS = {"M10": "m10_report.json", "M11": "m11_report.json", "M12": "m12_report.json", "M13": "m13_report.json"}
STUDY = {"M10": "{}_m10.yaml", "M11": "{}_dfm.yaml", "M12": "{}_assembly.yaml", "M13": "{}_tolerancing.yaml"}
RUNNING = {"M10", "M10_CONFIRM", "M11", "M11_APPLY", "M12", "M13", "AI_SUMMARY"}
_lock = threading.RLock()
_active: dict[str, str] = {}  # run name -> module running on it
PROVENANCE = "reported_provenance.json"


def busy() -> bool:
    """A canonical job occupies the solver/CAD engines across every source run."""
    with _lock:
        return bool(_active)


def running_jobs() -> list[str]:
    with _lock:
        return list(_active)


def _hash(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def _write(path: Path, value) -> None:
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False),encoding='utf-8')
    temporary.replace(path)


def _input_snapshot(run: Path) -> dict:
    from modules.downstream.common import snapshot
    values=snapshot(run)
    settings=run/'downstream_settings.json'
    values['settings:downstream_settings.json']=_hash(settings) if settings.is_file() else None
    for path in STUDIES.glob('*.yaml'):
        values['study:'+path.relative_to(ROOT).as_posix()]=_hash(path)
    path=ROOT/'scripts'/'requirement_status.py'
    if path.is_file():values['code:'+path.relative_to(ROOT).as_posix()]=_hash(path)
    return values


def _archive(run: Path, relative: str) -> Path | None:
    """Retain previous outputs; never recursively delete engineering evidence."""
    run=run.resolve()
    source=(run/relative).resolve()
    destination=(run/'.reported-history'/(relative.replace('/','-')+'-'+uuid.uuid4().hex)).resolve()
    if not source.is_relative_to(run) or source==run or not destination.is_relative_to(run):
        raise ValueError('Reported output history must remain within the source run.')
    if source.exists():
        destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.move(str(source),str(destination))
        return destination
    return None


def _report_current(run: Path, module: str, inputs: dict) -> bool:
    stamp=_read(run/PROVENANCE,{}).get(module,{})
    if stamp.get('source_inputs')!=inputs or not stamp.get('outputs'):
        return False
    record=(run/stamp.get('input_record','')).resolve()
    if not record.is_relative_to(run.resolve()) or not record.is_file() or _hash(record)!=stamp.get('input_record_sha256'):
        return False
    for name,digest in {**stamp.get('outputs',{}),**stamp.get('dependencies',{})}.items():
        path=(run/name).resolve()
        if not path.is_relative_to(run.resolve()) or not path.is_file() or _hash(path)!=digest:
            return False
    return True


def _stamp(run: Path, module: str, inputs: dict, job_input: Path) -> None:
    effective='M10' if module=='M10_CONFIRM' else 'M11' if module=='M11_APPLY' else module
    if effective=='AI_SUMMARY':
        paths=[run/'ai_summary.json',run/'ai_summary.md']
        dependencies=[run/'m9_results'/'m9_report.json',*[run/FOLDERS[key]/REPORTS[key] for key in FOLDERS]]
    else:
        paths=[p for p in (run/FOLDERS[effective]).rglob('*') if p.is_file() and p.suffix.lower() in {'.json','.yaml','.pdf','.png','.md','.dxf','.step','.sdoc','.joblib'}]
        dependencies=[]
    values=_read(run/PROVENANCE,{})
    values[effective]={'created_at':_now(),'source_inputs':inputs,'input_record':job_input.relative_to(run).as_posix(),
                       'input_record_sha256':_hash(job_input),
                       'outputs':{p.relative_to(run).as_posix():_hash(p) for p in paths if p.is_file()},
                       'dependencies':{p.relative_to(run).as_posix():_hash(p) for p in dependencies if p.is_file()}}
    _write(run/PROVENANCE,values)


def _read(path: Path, fallback=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _concept(run: Path) -> str | None:
    mesh = _read(run / "m8_cae" / "mesh_report.json", {})
    if mesh.get("concept_id"):
        return mesh["concept_id"]
    return _read(run / "m5_screening" / "screening_result.json", {}).get("selected_concept_id")


def study_file(run: Path, module: str) -> Path | None:
    path = STUDIES / STUDY[module].format(run_project(run).id)
    return path if path.is_file() else None


def view(run: Path) -> dict:
    """Everything the page shows for one run. A module without a report is listed as not run."""
    project = run_project(run)
    inputs=_input_snapshot(run)
    try:
        status = collect(run, project)
    except (OSError,ValueError):
        if not busy():raise
        status=_read(run/'requirement_status.json',{'rows':[],'counts':{},'requirements':0})
    jobs = _read(run / JOBS, {})
    with _lock:
        if run.name not in _active:
            for key,job in jobs.items():
                if job.get('status')=='RUNNING':
                    _record(run,key,status='INTERRUPTED',finished_at=_now(),error='The server restarted before this thread wrote a completion record.')
                    job.update(status='INTERRUPTED',error='The previous worker is no longer running.')
    modules = {}
    for module, folder in FOLDERS.items():
        report = _read(run / folder / REPORTS[module])
        fresh=_report_current(run,module,inputs) if report else False
        modules[module] = {"report": report, "study": (s.relative_to(ROOT).as_posix() if (s := study_file(run, module)) else None),
                           "job": jobs.get(module),'current':fresh,
                           'currency':'CURRENT' if fresh else 'STALE' if report else 'NOT_RUN'}
    # An imported or superseded report may still be inspected, but must not
    # contribute a current PASS in the requirement overview.
    from modules.downstream.common import current as enhanced_current,report as enhanced_report
    valid={'M9':enhanced_current(run,enhanced_report(run,'M9')),
           **{key:item['current'] for key,item in modules.items()}}
    counts={}
    for row in status.get('rows',[]):
        stale=False
        for line in row.get('lines',[]):
            if not valid.get(line.get('module'),False):
                line.update(recorded_status=line['status'],status='STALE')
                stale=True
        if stale:row.update(recorded_status=row['status'],status='STALE')
        counts[row['status']]=counts.get(row['status'],0)+1
    status['counts']=counts
    if status.get('m10_variant'):
        status['m10_variant']['current']=valid['M10']
    confirm_job = jobs.get("M10_CONFIRM")
    from modules.ai_layer import model_name
    with _lock:
        active=next((f'{module} on {name}' for name,module in _active.items()),None)
    return {"run": run.name, "project": project.id, "concept": _concept(run), "requirements": status,
            "ai_summary": _read(run / "ai_summary.json"), "ai_current":_report_current(run,'AI_SUMMARY',inputs),
            "ai_model": model_name(), "ai_job": jobs.get("AI_SUMMARY"),
            "ai_paused": os.environ.get('VAIPER_DISABLE_LOCAL_AI','1') != '0',
            "modules": modules, "confirm_job": confirm_job, "apply_job": jobs.get("M11_APPLY"),
            "busy": active,'attribution':'Integrated M9–M13 engineering workflows, linked to this source run.'}


def _record(run: Path, key: str, **fields) -> None:
    with _lock:
        jobs = _read(run / JOBS, {})
        jobs[key] = {**jobs.get(key, {}), **fields}
        _write(run/JOBS,jobs)


def _work(run: Path, module: str, body: dict) -> dict:
    concept = _concept(run)
    if module == "M10":
        from modules.m10_optimisation.study import run_study
        out = run / FOLDERS["M10"]
        if out.exists():
            _archive(run,FOLDERS['M10'])
        report = run_study(study_file(run, "M10"), out, base_concept=concept)
        return {"summary": f"optimum {report['optimum']['mass_g']} g" if report["optimum"] else "no candidate passed"}
    if module == "M10_CONFIRM":
        from modules.m10_optimisation.study import confirm
        target = run.parent / f"{run.name}-m10-confirm-{uuid.uuid4().hex[:8]}"
        if not target.resolve().is_relative_to(run.parent.resolve()):
            raise ValueError('Confirmation run must stay within the runs directory.')
        thickness = body.get("thickness") or "nominal"
        if thickness not in {"nominal", "thinnest"}:
            raise ValueError("Confirm at the nominal or the thinnest sheet.")
        report = confirm(run / FOLDERS["M10"], target, thickness=thickness, low_memory=body.get("low_memory") is True)
        return {"summary": report["confirmation"]["status"], "run": target.name}
    if module == "M11":
        from modules.m11_dfm.check import check_run
        _archive(run,FOLDERS['M11'])
        report = check_run(run, study_path=study_file(run, "M11"))
        return {"summary": f"{report['summary']['FAIL']} rule failures, flat pattern {report['flat_pattern']['status']}"}
    if module == "M11_APPLY":
        import yaml
        from modules.m11_dfm.check import apply_fixes
        approved = body.get("approved") or []
        approver = str(body.get("approver") or "").strip()
        if not approver or not approved:
            raise ValueError("Name the approving engineer and choose at least one fix.")
        offered=_read(run/FOLDERS['M11']/REPORTS['M11'],{}).get('fixes',[])
        for chosen in approved:
            if not any(item.get('status')=='PROPOSED' and all(item.get(key)==chosen.get(key) for key in ('parameter','to','rule','feature')) for item in offered):
                raise ValueError('Choose a current proposed fix that introduces no additional rule failures.')
        path = run / FOLDERS["M11"] / "approved_fixes.yaml"
        path.write_text(yaml.safe_dump({"approver": approver, "approved_at": _now(), "approved": approved}), encoding="utf-8")
        _archive(run,FOLDERS['M11']+'/corrected')
        result = apply_fixes(run, path, run / FOLDERS["M11"] / "corrected")
        return {"summary": f"rebuilt {result['concept_id']}; rules {result['rules']}"}
    if module == "AI_SUMMARY":
        from modules.ai_summary import summarise
        if (run/'ai_summary.json').exists():
            _archive(run,'ai_summary.json')
        out = summarise(run)
        used = sum(item["source"] == "model" for item in out["modules"].values())
        return {"summary": f"{used} of {len(out['modules'])} paragraphs written by the model, the rest by the rules"}
    if module == "M12":
        from modules.m12_dfa.check import check_run
        _archive(run,FOLDERS['M12'])
        report = check_run(run, study_file(run, "M12"))
        return {"summary": f"mistake-proofing {report['mistake_proofing']['status']}"}
    if module == "M13":
        from modules.m13_tolerancing.stack import run as run_m13
        _archive(run,FOLDERS['M13'])
        report = run_m13(run, study_file(run, "M13"))
        return {"summary": ", ".join(f"{p['feature']} {p['status']}" for p in report["hole_positions"])}
    raise ValueError(f"Unknown module {module}.")


def start(run: Path, module: str, body: dict) -> dict:
    """Run an attributed canonical module; one CAD/solver worker across all runs."""
    if module=='AI_SUMMARY' and os.environ.get('VAIPER_DISABLE_LOCAL_AI','1') != '0':
        raise ValueError('Local AI is paused. Engineering workflows remain available.')
    if module not in RUNNING:
        raise ValueError("Choose M10, M11, M12, M13 or AI_SUMMARY.")
    base = module.split("_")[0]
    if module not in {"M11_APPLY", "AI_SUMMARY"} and study_file(run, base) is None:
        raise ValueError(f"No study file {STUDY[base].format(run_project(run).id)} for this project.")
    if module == "M10_CONFIRM" and body.get("approve_solves") is not True:
        raise ValueError("Confirm that CalculiX may run every case on the optimum.")
    if module == "M10_CONFIRM" and not (_read(run / FOLDERS["M10"] / REPORTS["M10"], {}) or {}).get("optimum"):
        raise ValueError("Run M10 first; it found no optimum to confirm.")
    with _lock:
        if _active:
            active_run,active_module=next(iter(_active.items()))
            raise ValueError(f"{active_module} is already running on {active_run}; wait before starting another report job.")
        inputs=_input_snapshot(run)
        if module in {'M10_CONFIRM','M11_APPLY'}:
            owner='M10' if module=='M10_CONFIRM' else 'M11'
            if not _report_current(run,owner,inputs):
                raise ValueError(f'Regenerate the stale or unverified {owner} report before this action.')
        if module=='AI_SUMMARY':
            stale=[key for key in FOLDERS if (run/FOLDERS[key]/REPORTS[key]).is_file() and not _report_current(run,key,inputs)]
            if stale:raise ValueError('Regenerate stale reports before drafting AI text: '+', '.join(stale))
        _active[run.name] = module
        job_input=run/'.reported-inputs'/(uuid.uuid4().hex+'.json')
        job_input.parent.mkdir(parents=True,exist_ok=True)
        documents={path.relative_to(ROOT).as_posix():{'sha256':_hash(path),'text':path.read_text(encoding='utf-8')}
                   for path in STUDIES.glob('*.yaml')}
        try:
            _write(job_input,{'module':module,'run':run.name,'created_at':_now(),'source_inputs':inputs,'study_documents':documents,
                              'request':body})
            _record(run, module, status="RUNNING", started_at=_now(), finished_at=None, error=None, summary=None,
                    input_record=job_input.relative_to(run).as_posix())
        except Exception:
            _active.pop(run.name,None)
            raise

    def work():
        try:
            result = _work(run, module, body)
            _stamp(run,module,inputs,job_input)
            _record(run, module, status="DONE", finished_at=_now(),source_changed=inputs!=_input_snapshot(run),**result)
            status = view(run)['requirements']
            _write(run/'requirement_status.json',status)
            (run / "requirement_status.md").write_text(markdown(status), encoding="utf-8")
        except Exception as error:  # the page shows the reason; the server keeps running
            _record(run, module, status="FAILED", finished_at=_now(), error=f"{type(error).__name__}: {error}",
                    trace=traceback.format_exc()[-2000:])
        finally:
            with _lock:
                _active.pop(run.name, None)

    try:
        threading.Thread(target=work, name=f"{module}-{run.name}", daemon=True).start()
    except Exception as error:
        with _lock:
            _active.pop(run.name,None)
            _record(run,module,status='FAILED',finished_at=_now(),error=str(error))
        raise
    return {"module": module, "status": "RUNNING"}
