from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from core.project import ROOT, run_project
from schemas.pipeline import ConceptArtifact

STAGES = ('M9', 'M10', 'M11', 'M12', 'M13')
FOLDERS = {s: f'{s.lower()}_downstream' for s in STAGES}


def read(path, default=None):
    return json.loads(Path(path).read_text(encoding='utf-8')) if Path(path).is_file() else default


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def source(run):
    project = run_project(run)
    selected = read(run / 'm5_screening/screening_result.json', {}).get('selected_concept_id')
    if not selected:
        selected = read(run / 'm8_cae/mesh_report.json', {}).get('concept_id')
    if not selected:
        raise ValueError('The run has no selected concept.')
    artifact = ConceptArtifact.model_validate(read(run / 'm4_concepts' / f'{selected}_metadata.json'))
    artifact.step_path = str(run / 'm4_concepts' / f'{selected}.step')
    if not Path(artifact.step_path).is_file():
        raise ValueError('Selected STEP file is missing.')
    return project, artifact


def snapshot(run):
    files = []
    for folder in ('m4_concepts', 'm5_screening', 'm6_dfmea', 'm7_dvp', 'm8_cae', 'verification_evidence'):
        files.extend(p for p in (run / folder).rglob('*') if p.is_file() and p.suffix in {'.json', '.step', '.inp', '.yaml'})
    project, _ = source(run)
    result = {str(p.relative_to(run)).replace('\\', '/'): digest(p) for p in sorted(files)}
    result.update({'project:' + str(p.relative_to(ROOT)).replace('\\', '/'): digest(p)
                   for p in project.input_files() if p.is_file()})
    # A report is evidence of the algorithms as well as their data. Keep the
    # numerical, geometry and downstream code in its input contract. These
    # small text files are hashed directly; a timestamp-only cache could miss
    # a restored or externally edited source file.
    code = {ROOT / 'orchestrator.py', ROOT / 'scripts' / 'run_downstream.py',
            ROOT / 'pyproject.toml', ROOT / 'uv.lock'}
    for directory in ('core', 'modules', 'schemas', 'families', 'workbench'):
        code.update(p for p in (ROOT / directory).rglob('*.py') if '__pycache__' not in p.parts)
    code.update((ROOT / 'studies').glob('*.yaml'))
    code.update((ROOT / 'studies').glob('*.json'))
    result.update({'code:' + p.relative_to(ROOT).as_posix(): digest(p)
                   for p in sorted(code) if p.is_file()})
    return result


def folder(run, stage):
    return run / FOLDERS[stage]


def report(run, stage):
    return read(folder(run, stage) / 'report.json')


def current(run, value, inputs=None):
    if not value or value.get('source_inputs') != (inputs if inputs is not None else snapshot(run)):
        return False
    settings = read(run / 'downstream_settings.json')
    if settings is not None and settings != value.get('settings'):
        return False
    for name, expected in value.get('dependencies', {}).items():
        path = run / name
        if not path.is_file() or digest(path) != expected:
            return False
    return all((run / name).is_file() and digest(run / name) == sha for name, sha in value.get('artifacts', {}).items())


def gate_current(run, stage, inputs=None):
    target = folder(run, stage) / 'report.json'
    review = read(folder(run, stage) / 'review.json', {})
    return bool(target.is_file() and review.get('decision') == 'approved' and
                review.get('report_sha256') == digest(target) and current(run, read(target), inputs))


def save_report(run, stage, settings, data, files=(), dependencies=()):
    target = folder(run, stage)
    target.mkdir(parents=True, exist_ok=True)
    from .narration import explain
    explanation=explain(run,stage,data,settings)
    value = {'schema_name': 'vaiper.downstream_report', 'schema_version': '1.0.0',
             'stage': stage, 'run_id': run.name, 'created_at': now(),
             'method': 'Deterministic engineering tools; engineer review required.',
             'settings': settings.model_dump(mode='json'), 'source_inputs': snapshot(run),
             'dependencies': {p.relative_to(run).as_posix(): digest(p) for p in dependencies if p.is_file()},
             'artifacts': {p.relative_to(run).as_posix(): digest(p) for p in files if p.is_file()},
             'narration':explanation, **data}
    write(target / 'report.json', value)
    with (run / 'downstream_audit.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'at': now(), 'stage': stage, 'event': 'generated', 'sha256': digest(target / 'report.json')}) + '\n')
    return value


def review(run, stage, decision, engineer, reference, notes=''):
    if decision not in {'approved', 'needs_changes'} or not engineer.strip() or not reference.strip():
        raise ValueError('Choose a decision and enter the engineer and review reference.')
    value = report(run, stage)
    if not current(run, value):
        raise ValueError('This report is missing or stale. Generate it again before review.')
    if decision == 'approved' and not value.get('review_ready'):
        raise ValueError('Resolve the report open items before approving this stage.')
    record = {'at': now(), 'decision': decision, 'engineer': engineer.strip(), 'reference': reference.strip(),
              'notes': notes, 'report_sha256': digest(folder(run, stage) / 'report.json')}
    write(folder(run, stage) / 'review.json', record)
    with (run / 'downstream_audit.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'stage': stage, 'event': 'review', **record}) + '\n')
    return record
