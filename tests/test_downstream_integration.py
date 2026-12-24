"""Protect downstream evidence and serialize jobs with the existing workbench."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock, patch

from modules.downstream import common, web
from modules.downstream.contracts import Settings
from workbench.server import Handler, WorkbenchServer, workbench_artifacts


class SourceCodeCurrencyTests(unittest.TestCase):
    def test_changed_algorithm_invalidates_evidence_even_with_unchanged_file_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            run=root/'runs'/'example'
            run.mkdir(parents=True)
            code=root/'modules'/'downstream'/'calculation.py'
            code.parent.mkdir(parents=True)
            code.write_text('answer = 1\n',encoding='utf-8')
            (root/'pyproject.toml').write_text('[project]\nname="test"\n',encoding='utf-8')
            (root/'uv.lock').write_text('version = 1\n',encoding='utf-8')
            (root/'core').mkdir()
            (root/'core'/'geometry.py').write_text('geometry = 1\n',encoding='utf-8')
            project=SimpleNamespace(input_files=lambda: [])
            settings=Settings()
            common.write(run/'downstream_settings.json',settings.model_dump(mode='json'))
            with patch.object(common,'ROOT',root), patch.object(common,'source',return_value=(project,None)):
                value=common.save_report(run,'M11',settings,{'review_ready':True})
                self.assertIn('code:modules/downstream/calculation.py',value['source_inputs'])
                self.assertIn('code:core/geometry.py',value['source_inputs'])
                self.assertIn('code:pyproject.toml',value['source_inputs'])
                self.assertIn('code:uv.lock',value['source_inputs'])
                common.review(run,'M11','approved','Engineer','REVIEW-01')
                self.assertTrue(common.gate_current(run,'M11'))
                before=code.stat()
                code.write_text('answer = 2\n',encoding='utf-8')
                os.utime(code,ns=(before.st_atime_ns,before.st_mtime_ns))
                self.assertFalse(common.current(run,value))
                self.assertFalse(common.gate_current(run,'M11'))

    def test_dependency_lock_change_invalidates_the_current_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            run=root/'runs'/'example';run.mkdir(parents=True)
            lock=root/'uv.lock';lock.write_text('version = 1\n',encoding='utf-8')
            project=SimpleNamespace(input_files=lambda: [])
            with patch.object(common,'ROOT',root),patch.object(common,'source',return_value=(project,None)):
                value=common.save_report(run,'M11',Settings(),{'review_ready':True})
                self.assertTrue(common.current(run,value))
                lock.write_text('version = 2\n',encoding='utf-8')
                self.assertFalse(common.current(run,value))


class DrawingFeatureCoverageTests(unittest.TestCase):
    def test_uncovered_mating_slot_keeps_drawing_release_open(self):
        from modules.downstream import drawing
        with tempfile.TemporaryDirectory() as directory:
            run=Path(directory)
            step=run/'part.step';step.write_text('test geometry',encoding='utf-8')
            features=[{'tag':'hole','kind':'bolt_hole','axis':[0,0,1],
                       'position_mm':[0,0,0],'size_mm':11.0},
                      {'tag':'locator_slot','kind':'slot','axis':[0,0,1],
                       'position_mm':[20,0,0],'size_mm':8.0}]
            common.write(run/'m4_concepts'/'part_features.json',{'features':features})
            interface=[SimpleNamespace(region_tag='hole'),SimpleNamespace(region_tag='locator_slot')]
            project=SimpleNamespace(interfaces=lambda *args:interface,
                                    family=SimpleNamespace(template=lambda name:SimpleNamespace(draft_layout=False)))
            artifact=SimpleNamespace(step_path=str(step),parameters=SimpleNamespace(concept_id='part',template_name='test'),
                                     tagged_regions=[SimpleNamespace(tag=name) for name in ('face','hole','locator_slot')])
            settings=Settings.model_validate({'drawing':{
                'material':'steel','coating':'coat','interface_reference':'IF-01',
                'capability_reference':'CP-01','datum_reference':'DAT-01','tolerance_reference':'TOL-01',
                'general_tolerance_mm':0.1,'position_tolerance_mm':0.2,
                'datums':{'A':'face','B':'hole','C':'locator_slot'},
                'stacks':[{'tag':'hole','mate_centre_mm':[0,0,0], 'bracket_sigma_mm':0.001,
                           'mate_sigma_mm':0.001,'minimum_hole_diameter_mm':11.0,
                           'maximum_bolt_diameter_mm':10.0,'reference':'CP-01'}]}})
            with patch.object(drawing,'source',return_value=(project,artifact)), \
                 patch.object(drawing,'gate_current',return_value=True), \
                 patch.object(drawing,'render_exports',return_value=[]), \
                 patch.object(drawing,'save_report',side_effect=lambda r,s,c,data,*a:data):
                result=drawing.generate(run,settings)
            self.assertFalse(result['review_ready'])
            self.assertTrue(any('missing mating features' in item and 'locator_slot' in item
                                for item in result['open_items']))


class WorkbenchJobCoordinationTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.runs=Path(self.temporary.name)
        self.run=self.runs/'example'
        self.run.mkdir()
        self.server=SimpleNamespace(lock=RLock(),active_run=Mock(return_value=None),
                                    solves=SimpleNamespace(active=Mock(return_value=False)),legacy_solving=False)
        self.handler=SimpleNamespace(server=self.server,send_json=Mock())
        self.patches=[patch('workbench.server.RUNS',self.runs),
                      patch('workbench.server.run_path',return_value=self.run)]
        for item in self.patches:item.start();self.addCleanup(item.stop)
        web.PROCESSES.clear()

    def mutate(self,action='settings',**extra):
        web.dispatch(self.handler,'POST',['api','downstream','example'],
                     {'action':action,'settings':Settings().model_dump(mode='json'),**extra})

    def test_all_mutations_wait_for_the_active_source_pipeline(self):
        self.server.active_run.return_value='example'
        for action in ('settings','generate','review','release'):
            with self.subTest(action=action),self.assertRaisesRegex(ValueError,'pipeline run'):
                self.mutate(action,stage='M9')
        self.assertFalse((self.run/'downstream_settings.json').exists())

    def test_mutations_wait_for_queue_and_legacy_solver_jobs(self):
        self.server.solves.active.return_value=True
        with self.assertRaisesRegex(ValueError,'CalculiX'):
            self.mutate()
        self.server.solves.active.return_value=False
        self.server.legacy_solving=True
        with self.assertRaisesRegex(ValueError,'CalculiX'):
            self.mutate()

    def test_worker_completion_cannot_be_overwritten_by_the_parent(self):
        def complete_before_popen_returns(*args,**kwargs):
            common.write(self.run/'downstream_job.json',{'stage':'M9','status':'COMPLETED','pid':123})
            return SimpleNamespace(pid=123,poll=lambda: 0)
        with patch.object(web.subprocess,'Popen',side_effect=complete_before_popen_returns):
            self.mutate('generate',stage='M9')
        self.assertEqual(common.read(self.run/'downstream_job.json')['status'],'COMPLETED')
        self.assertEqual(self.handler.send_json.call_args.args[1],202)

    def test_fast_start_is_visible_until_the_worker_publishes_its_pid(self):
        child=SimpleNamespace(pid=123,poll=lambda: None)
        with patch.object(web.subprocess,'Popen',return_value=child):
            self.mutate('generate',stage='M9')
        self.assertEqual(web.job_status(self.run,include_log=False)['status'],'RUNNING')
        self.assertEqual(web.active_jobs(self.runs),['example'])
        with self.assertRaisesRegex(ValueError,'downstream job'):
            self.mutate('settings')

    def test_liveness_check_preserves_a_concurrently_completed_worker_record(self):
        jobfile=self.run/'downstream_job.json'
        common.write(jobfile,{'status':'RUNNING','stage':'M9','pid':None})
        def finish_during_poll():
            common.write(jobfile,{'status':'COMPLETED','stage':'M9','pid':123})
            return 0
        web.PROCESSES[self.run.name]=SimpleNamespace(poll=finish_during_poll)
        self.assertEqual(web.job_status(self.run,include_log=False)['status'],'COMPLETED')
        self.assertEqual(common.read(jobfile)['status'],'COMPLETED')

    def test_spawn_failure_records_failure_instead_of_leaving_a_running_job(self):
        with patch.object(web.subprocess,'Popen',side_effect=OSError('test spawn failure')):
            with self.assertRaises(OSError):self.mutate('generate',stage='M9')
        self.assertEqual(common.read(self.run/'downstream_job.json')['status'],'FAILED')
        self.assertEqual(web.active_jobs(self.runs),[])

    def test_unknown_stage_does_not_mutate_settings(self):
        with self.assertRaisesRegex(ValueError,'Choose M9'):
            self.mutate('generate',stage='M999')
        self.assertFalse((self.run/'downstream_settings.json').exists())

    def test_get_remains_available_while_pipeline_or_solver_is_busy(self):
        self.server.active_run.return_value='example'
        self.server.solves.active.return_value=True
        with patch.object(web,'snapshot',return_value={}):
            web.dispatch(self.handler,'GET',['api','downstream','example'])
        self.assertEqual(self.handler.send_json.call_args.args[0]['run_id'],'example')

    def legacy_request(self,suffix,body):
        request=Handler.__new__(Handler)
        request.path='/api/runs/example/'+suffix
        data=json.dumps(body).encode('utf-8')
        request.rfile=io.BytesIO(data)
        request.headers=Message()
        request.headers['Host']='127.0.0.1:8876'
        request.headers['Content-Type']='application/json'
        request.headers['Content-Length']=str(len(data))
        self.server.server_port=8876
        request.server=self.server
        request.send_json=Mock()
        request.log_error=Mock()
        with patch('workbench.server.run_summary',return_value={'status':'complete'}), \
             patch.object(web,'active_jobs',return_value=['another-run']):
            request.dispatch('POST')
        return request.send_json.call_args.args

    def test_legacy_single_case_solve_waits_for_downstream_jobs(self):
        with patch('workbench.server.solve_and_record') as solve:
            payload,status=self.legacy_request('solve-case',{'activity_id':'DVP-1'})
        self.assertEqual(status,400)
        self.assertIn('M9',payload['error'])
        solve.assert_not_called()
        self.assertFalse(self.server.legacy_solving)

    def test_legacy_queue_start_and_resume_wait_for_downstream_jobs(self):
        self.server.solves.start=Mock()
        for action in ('start','resume'):
            with self.subTest(action=action):
                payload,status=self.legacy_request('solve-queue',{'action':action})
                self.assertEqual(status,400)
                self.assertIn('M9',payload['error'])
        self.server.solves.start.assert_not_called()

    def test_source_evidence_and_review_edits_wait_for_downstream_jobs(self):
        with patch('workbench.server.record_report') as record:
            payload,status=self.legacy_request('evidence',{})
            self.assertEqual(status,400)
            self.assertIn('M9',payload['error'])
            record.assert_not_called()
        for route in ('preflight','working-load-assembly','locator-draft','review','dfmea-review'):
            with self.subTest(route=route):
                payload,status=self.legacy_request(route,{})
                self.assertEqual(status,400)
                self.assertIn('M9',payload['error'])

    def test_new_pipeline_waits_for_downstream_work(self):
        with patch.object(web,'active_jobs',return_value=['example']):
            with self.assertRaisesRegex(ValueError,'M9'):
                WorkbenchServer.launch_pipeline(self.server,{})


class NestedArtifactTests(unittest.TestCase):
    def test_nested_artifacts_are_downloadable_but_external_paths_are_not(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            run=root/'example';run.mkdir()
            nested=run/'m10_downstream'/'trials'/'doe-00'/'cad'/'part.step'
            nested.parent.mkdir(parents=True)
            nested.write_text('STEP data',encoding='utf-8')
            outside=root/'outside.txt';outside.write_text('outside',encoding='utf-8')
            relative=nested.relative_to(run).as_posix()
            common.write(run/'m10_downstream'/'report.json',{'artifacts':{
                relative:common.digest(nested),'../outside.txt':common.digest(outside)}})
            exported=workbench_artifacts(run)
            self.assertIn(relative,exported)
            self.assertNotIn('../outside.txt',exported)


if __name__=='__main__':unittest.main()
