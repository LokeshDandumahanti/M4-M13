"""Run downstream workflows: python -m scripts.run_downstream runs/c7b-full --stage M13.

Run settings are in downstream_settings.json. Outputs remain draft until reviewed.
"""
from __future__ import annotations

import argparse
import os
import traceback
import shutil
import uuid
from pathlib import Path

from modules.downstream.common import STAGES, folder, now, read, write
from modules.downstream.contracts import Settings


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path)
    parser.add_argument('--stage',choices=[*STAGES,'all'],required=True)
    parser.add_argument('--settings',type=Path)
    parser.add_argument('--solve',action='store_true',help='M9: solve all cases as exploratory before assessment')
    parser.add_argument('--job-file',type=Path)
    args=parser.parse_args()
    run=args.run.resolve()
    config=Settings.model_validate(read(args.settings or run/'downstream_settings.json',{}))
    write(run/'downstream_settings.json',config.model_dump(mode='json'))
    status={'stage':args.stage,'started_at':now(),'pid':os.getpid(),'status':'RUNNING'}
    if args.job_file:write(args.job_file,status)
    try:
        for stage in (STAGES if args.stage=='all' else [args.stage]):
            print('Starting '+stage,flush=True)
            previous=folder(run,stage)
            if previous.is_dir() and any(previous.iterdir()):
                history=run/'.downstream-history'/(stage+'-'+uuid.uuid4().hex)
                if not previous.resolve().is_relative_to(run) or not history.resolve().is_relative_to(run):
                    raise ValueError('Stage history must stay inside the source run.')
                history.parent.mkdir(parents=True,exist_ok=True)
                shutil.move(str(previous),str(history))
                print('Previous stage outputs retained in '+str(history.relative_to(run)),flush=True)
            if stage=='M9':
                from modules.downstream.results import generate
                generate(run,config,solve=args.solve)
            else:
                from importlib import import_module
                name={'M10':'optimisation','M11':'manufacturing','M12':'assembly','M13':'drawing'}[stage]
                import_module('modules.downstream.'+name).generate(run,config)
            print('Finished '+stage,flush=True)
        status.update(status='COMPLETED',finished_at=now())
    except Exception as exc:
        traceback.print_exc()
        status.update(status='FAILED',finished_at=now(),error=str(exc))
        if args.job_file:write(args.job_file,status)
        return 1
    if args.job_file:write(args.job_file,status)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
