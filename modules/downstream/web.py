from __future__ import annotations

import json
import subprocess
import sys
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from .common import STAGES, current, digest, folder, gate_current, now, read, report, review, snapshot, write
from .contracts import Settings

LOCK=RLock()
PROCESSES={}


def job_status(run, *, include_log=True):
    path=run/'downstream_job.json'
    job=read(path,{})
    if job.get('status')=='RUNNING':
        import psutil
        try:
            if job.get('pid') is None:
                # The parent writes RUNNING before spawn. Until the worker
                # publishes its PID, its retained process handle is the source
                # of truth; never overwrite a fast worker's completion record.
                process=PROCESSES.get(run.name)
                if process is not None:
                    running=process.poll() is None
                else:
                    # A server restart can lose the retained handle during
                    # the short interval before the worker records its PID.
                    try:
                        age=(datetime.now(timezone.utc)-datetime.fromisoformat(job['started_at'])).total_seconds()
                        running=0<=age<30
                    except (KeyError,ValueError,TypeError):running=False
            else:
                process=psutil.Process(job['pid'])
                command=' '.join(process.cmdline())
                running='scripts.run_downstream' in command and str(run.resolve()) in command and process.is_running()
        except (psutil.NoSuchProcess,psutil.AccessDenied,KeyError):running=False
        if not running:
            latest=read(path,{})
            if latest!=job:
                # The worker may have completed after our first read and
                # before the liveness check. Preserve its terminal record.
                job=latest
            else:
                job.update(status='INTERRUPTED',error='The worker exited before writing a completion record.')
                write(path,job)
    if not include_log:
        return job
    log=run/'downstream_job.log'
    tail=''
    if log.is_file():
        with log.open('rb') as stream:
            stream.seek(0,2)
            stream.seek(max(0,stream.tell()-12000))
            tail=stream.read().decode('utf-8',errors='replace')
    return {**job,'log':tail}


def active_jobs(runs):
    """Return active downstream workers across runs, including recovered workers."""
    with LOCK:
        jobs=[path.parent.name for path in Path(runs).glob('*/downstream_job.json')
              if not path.parent.is_symlink() and job_status(path.parent,include_log=False).get('status')=='RUNNING']
        from workbench import downstream_view
        reported=downstream_view.running_jobs() if hasattr(downstream_view,'running_jobs') else list(downstream_view._active)
        return sorted(set(jobs+reported))


def ensure_workbench_idle(server, run):
    if server.active_run()==run.name:
        raise ValueError('Wait for this pipeline run to finish before changing downstream settings, outputs or reviews.')
    if server.solves.active() or server.legacy_solving:
        raise ValueError('Wait for the active CalculiX solve before changing downstream settings, outputs or reviews.')


def dispatch(handler,method,parts,body=None):
    from workbench.server import ROOT,RUNS,run_path
    if len(parts)!=3:
        raise FileNotFoundError('Downstream route not found.')
    run=run_path(parts[2])
    # Legacy solver starts hold the same main lock before checking LOCK. Keep
    # this order so neither side can pass an idle check concurrently.
    with (handler.server.lock if method!='GET' else nullcontext()), LOCK:
        if method=='GET':
            inputs=snapshot(run)
            stages={}
            for stage in STAGES:
                value=report(run,stage)
                stages[stage]={'report':value,'current':current(run,value,inputs),
                               'review':read(folder(run,stage)/'review.json'),
                               'approved':gate_current(run,stage,inputs)}
            release=read(folder(run,'M13')/'release.json')
            release_valid=bool(release and all(gate_current(run,s,inputs) for s in ('M11','M12','M13')) and
                               release.get('source_report_sha256')==digest(folder(run,'M13')/'report.json') and
                               all((folder(run,'M13')/p).is_file() and digest(folder(run,'M13')/p)==sha for p,sha in release.get('files',{}).items()) and
                               all(digest(folder(run,s)/'review.json')==sha for s,sha in release.get('reviews',{}).items()))
            handler.send_json({'run_id':run.name,'settings':read(run/'downstream_settings.json',Settings().model_dump(mode='json')),
                               'job':job_status(run),'stages':stages,'release':release,'release_current':release_valid})
            return
        action=body.get('action')
        ensure_workbench_idle(handler.server,run)
        if active_jobs(RUNS):
            raise ValueError('A downstream job is already running. Wait for it to finish before changing settings or reviews.')
        if action in {'generate','settings'}:
            config=Settings.model_validate(body.get('settings',{}))
            stage=body.get('stage')
            if action=='generate' and stage not in STAGES:raise ValueError('Choose M9, M10, M11, M12 or M13.')
            write(run/'downstream_settings.json',config.model_dump(mode='json'))
            if action=='settings':handler.send_json({'saved':True});return
            jobfile=run/'downstream_job.json'
            command=[sys.executable,'-u','-m','scripts.run_downstream',str(run),'--stage',stage,'--job-file',str(jobfile)]
            if stage=='M9' and body.get('solve') is True:command.append('--solve')
            write(jobfile,{'stage':stage,'status':'RUNNING','pid':None,'started_at':now()})
            try:
                with (run/'downstream_job.log').open('w',encoding='utf-8') as log:
                    child=subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            except OSError as exc:
                write(jobfile,{'stage':stage,'status':'FAILED','finished_at':now(),'error':str(exc)})
                raise
            PROCESSES[run.name]=child
            handler.send_json({'status':'RUNNING','stage':stage},202)
        elif action=='review':
            stage=body.get('stage')
            if stage not in STAGES:raise ValueError('Choose a valid stage.')
            handler.send_json(review(run,stage,body.get('decision'),str(body.get('engineer','')),str(body.get('reference','')),str(body.get('notes',''))))
        elif action=='release':
            from .drawing import release
            handler.send_json(release(run,str(body.get('engineer','')),str(body.get('reference',''))))
        else:raise ValueError('Unknown downstream action.')
