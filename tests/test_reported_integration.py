"""Integration contracts around the attributed original downstream modules."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from workbench import downstream_view as original


class ReportedIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.run=self.root/'source';self.run.mkdir()
        original._active.clear()

    def tearDown(self):
        original._active.clear();self.temp.cleanup()

    def test_archive_retains_prior_engineering_outputs(self):
        folder=self.run/'m10_optimisation';folder.mkdir()
        (folder/'evidence.txt').write_text('original engineering result')
        kept=original._archive(self.run,'m10_optimisation')
        self.assertFalse(folder.exists())
        self.assertEqual((kept/'evidence.txt').read_text(),'original engineering result')
        self.assertTrue(kept.resolve().is_relative_to(self.run.resolve()))

    def test_archive_rejects_escape_and_source_run_itself(self):
        for value in ('..','../outside','.'):
            with self.subTest(value=value),self.assertRaises(ValueError):original._archive(self.run,value)
        self.assertTrue(self.run.exists())

    def test_current_requires_immutable_inputs_and_unchanged_outputs(self):
        target=self.run/original.FOLDERS['M11'];target.mkdir()
        report=target/original.REPORTS['M11'];report.write_text('{}')
        inputs=self.run/'inputs.json';inputs.write_text('{}')
        source={'code':'version1'}
        original._stamp(self.run,'M11',source,inputs)
        self.assertTrue(original._report_current(self.run,'M11',source))
        self.assertFalse(original._report_current(self.run,'M11',{'code':'version2'}))
        report.write_text('{"changed":true}')
        self.assertFalse(original._report_current(self.run,'M11',source))
        report.write_text('{}');inputs.write_text('{"changed":true}')
        self.assertFalse(original._report_current(self.run,'M11',source))

    def test_unverified_imported_report_is_not_current(self):
        target=self.run/original.FOLDERS['M11'];target.mkdir()
        (target/original.REPORTS['M11']).write_text('{}')
        self.assertFalse(original._report_current(self.run,'M11',{}))

    def test_ai_currency_tracks_its_report_dependencies_and_markdown(self):
        target=self.run/original.FOLDERS['M12'];target.mkdir()
        dependency=target/original.REPORTS['M12'];dependency.write_text('{}')
        (self.run/'ai_summary.json').write_text('{}')
        (self.run/'ai_summary.md').write_text('checked summary')
        inputs=self.run/'inputs.json';inputs.write_text('{}')
        original._stamp(self.run,'AI_SUMMARY',{},inputs)
        self.assertTrue(original._report_current(self.run,'AI_SUMMARY',{}))
        dependency.write_text('{"changed":true}')
        self.assertFalse(original._report_current(self.run,'AI_SUMMARY',{}))

    def test_global_busy_lists_runs_and_prevents_another_original_job(self):
        original._active['another']='M10'
        self.assertTrue(original.busy())
        self.assertEqual(original.running_jobs(),['another'])
        with patch.object(original,'study_file',return_value=self.root/'study.yaml'),self.assertRaisesRegex(ValueError,'already running on another'):
            original.start(self.run,'M11',{})

    def test_stale_m10_cannot_launch_full_confirmation(self):
        target=self.run/original.FOLDERS['M10'];target.mkdir()
        (target/original.REPORTS['M10']).write_text(json.dumps({'optimum':{'mass_g':248.6}}))
        with patch.object(original,'study_file',return_value=self.root/'study.yaml'),\
             patch.object(original,'_input_snapshot',return_value={}),self.assertRaisesRegex(ValueError,'stale or unverified'):
            original.start(self.run,'M10_CONFIRM',{'approve_solves':True})
        self.assertFalse(original.busy())

    def test_thread_start_failure_releases_global_slot(self):
        studies=self.root/'studies';studies.mkdir()
        with patch.object(original,'STUDIES',studies),patch.object(original,'ROOT',self.root),\
             patch.object(original,'study_file',return_value=studies/'example.yaml'),\
             patch.object(original,'_input_snapshot',return_value={'source':'checked'}),\
             patch.object(original.threading,'Thread') as thread:
            thread.return_value.start.side_effect=RuntimeError('thread creation failed')
            with self.assertRaisesRegex(RuntimeError,'thread creation failed'):original.start(self.run,'M11',{})
        self.assertFalse(original.busy())
        self.assertEqual(json.loads((self.run/original.JOBS).read_text())['M11']['status'],'FAILED')
        self.assertEqual(len(list((self.run/'.reported-inputs').glob('*.json'))),1)

    def test_view_downgrades_stale_pass_evidence(self):
        target=self.run/original.FOLDERS['M11'];target.mkdir()
        (target/original.REPORTS['M11']).write_text('{}')
        status={'rows':[{'req_id':'REQ-1','status':'PASS','lines':[{'module':'M11','status':'PASS','evidence':'old'}]}],
                'counts':{'PASS':1},'requirements':1}
        with patch.object(original,'run_project',return_value=SimpleNamespace(id='example')),\
             patch.object(original,'_input_snapshot',return_value={}),patch.object(original,'collect',return_value=status),\
             patch.object(original,'study_file',return_value=None):
            value=original.view(self.run)
        self.assertEqual(value['requirements']['rows'][0]['status'],'STALE')
        self.assertEqual(value['requirements']['counts'],{'STALE':1})
        self.assertFalse(value['modules']['M11']['current'])

    def test_interrupted_thread_record_does_not_poll_forever_after_restart(self):
        (self.run/original.JOBS).write_text(json.dumps({'M11':{'status':'RUNNING'}}))
        with patch.object(original,'run_project',return_value=SimpleNamespace(id='example')),\
             patch.object(original,'_input_snapshot',return_value={}),\
             patch.object(original,'collect',return_value={'rows':[],'counts':{},'requirements':0}),\
             patch.object(original,'study_file',return_value=None):value=original.view(self.run)
        self.assertEqual(value['modules']['M11']['job']['status'],'INTERRUPTED')


if __name__=='__main__':unittest.main()
