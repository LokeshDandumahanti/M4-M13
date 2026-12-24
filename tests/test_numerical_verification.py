"""Automatic numerical checks must fail closed and never mutate solver evidence."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from tests.test_simulation_view import block, frd, digest
from tests import test_simulation_view as fixture_module
from workbench import numerical_verification as nv


class NumericalVerificationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture_module.SimulationViewTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.run=self.fixture.run

    def force_result(self, reaction=-100., support_load=0.):
        if support_load:
            self.fixture.deck.write_text(self.fixture.deck.read_text().replace("4,3,100",f"4,3,100\n1,3,{support_load}"))
        rows={1:(0,0,reaction+support_load),2:(0,0,0),3:(0,0,0),4:(0,0,100)}
        forces=block("DISP",rows).replace("DISP","FORC").replace("D1","F1").replace("D2","F2").replace("D3","F3")
        self.fixture.result.write_text(frd().replace(" 9999\n",forces+" 9999\n"),encoding="ascii")

    def test_force_balance_pass_fail_and_support_load_subtraction(self):
        self.force_result()
        good=nv.reaction_balance(self.run,"CASE")
        self.assertEqual(good["status"],"PASS")
        self.assertEqual(good["reaction_N"],[0.,0.,-100.])
        self.assertEqual(good["residual_norm_N"],0)
        self.force_result(reaction=-80)
        self.assertEqual(nv.reaction_balance(self.run,"CASE")["status"],"FAIL")
        self.force_result(reaction=-110,support_load=10)
        adjusted=nv.reaction_balance(self.run,"CASE")
        self.assertEqual(adjusted["status"],"PASS")
        self.assertEqual(adjusted["applied_N"][2],110)
        self.assertEqual(adjusted["reaction_N"][2],-110)

    def test_missing_rf_is_not_a_pass(self):
        self.fixture.write_result()
        self.assertEqual(nv.reaction_balance(self.run,"CASE")["status"],"NOT_AVAILABLE")

    def test_bodyloads_rigid_couplings_and_multistep_are_not_guessed(self):
        source=self.fixture.deck.read_text()
        for card in ("*DLOAD\nEALL,GRAV,9810,0,0,-1\n", "*RIGID BODY,NSET=BASE,REF NODE=4\n", "*STEP\n*STATIC\n*END STEP\n"):
            with self.subTest(card=card):
                self.fixture.deck.write_text(source+card)
                self.force_result()
                self.assertEqual(nv.reaction_balance(self.run,"CASE")["status"],"NOT_AVAILABLE")

    def test_retained_dat_rf_uses_current_completed_evidence(self):
        record_path,record,retained=self.fixture.make_recorded_result()
        self.fixture.deck.write_text(self.fixture.deck.read_text().replace("*END STEP","*NODE PRINT,NSET=BASE\nRF\n*END STEP"))
        record["inputs"]=[{"file":path.relative_to(self.run).as_posix(),"sha256":digest(path)} for path in (self.fixture.deck,self.fixture.mesh,self.fixture.sets)]
        dat=retained.with_suffix('.dat')
        dat.write_text(' forces (fx,fy,fz) for set BASE and time  0.1000000E+01\n\n1 0 0 -100\n2 0 0 0\n3 0 0 0\n\n')
        record['output_files'].append(dat.relative_to(self.run).as_posix())
        record_path.write_text(json.dumps(record))
        value=nv.reaction_balance(self.run,'CASE')
        self.assertEqual(value['status'],'PASS')
        self.assertIn('DAT',value['source'])
        record['solver_result']['completed']=False
        record_path.write_text(json.dumps(record))
        self.assertEqual(nv.reaction_balance(self.run,'CASE')['status'],'NOT_AVAILABLE')

    def test_corrupt_or_incomplete_rf_is_unavailable(self):
        self.force_result()
        self.fixture.result.write_text(self.fixture.result.read_text().replace(' 9999\n',''))
        self.assertEqual(nv.reaction_balance(self.run,'CASE')['status'],'NOT_AVAILABLE')

    def test_convergence_requires_distinct_effectively_finer_meshes(self):
        levels=[{'node_count':n,'element_count':e,'effective_h_mm':h,'mesh_sha256':key,'metrics':{'stress':value}}
                for n,e,h,key,value in [(100,50,3,'a',100),(200,100,2,'b',99),(400,200,1,'c',98)]]
        self.assertTrue(all(item['within_tolerance'] for item in nv._compare(levels,.05)))
        levels[2]={**levels[1],'metrics':{'stress':99}}
        self.assertFalse(nv._compare(levels,.05)[-1]['within_tolerance'])
        self.assertFalse(nv._compare(levels,.05)[-1]['effective_refinement'])

    def test_invalid_or_unbounded_refinement_settings_rejected(self):
        for options in ({'mesh_sizes_mm':[5,7,10]}, {'mesh_sizes_mm':[10,10,5]}, {'mesh_sizes_mm':[1,2,3]},
                        {'max_nodes':1000000},{'memory_budget_mb':100000},{'timeout_s':100000},{'relative_tolerance':float('nan')},{'unknown':1}):
            with self.subTest(options=options),self.assertRaises(ValueError):
                nv._options(options)

    def make_job(self,status='RUNNING'):
        job_id='f'*32
        directory=self.run/nv.FOLDER/job_id
        job={'id':job_id,'run':self.run.name,'case_id':'CASE','status':status,'source_inputs':{'source':'a'},'pid':999999}
        nv._write(directory/'job.json',job)
        nv._write(self.run/nv.FOLDER/'latest.json',{'id':job_id})
        return directory,job

    def test_dead_worker_not_trusted_and_source_changes_are_stale(self):
        directory,job=self.make_job()
        with patch.object(nv,'_owned_process',return_value=None),patch.object(nv,'_source_inputs',return_value={'source':'a'}):
            value=nv.status(self.run)
            self.assertEqual(value['job']['status'],'FAILED')
        with patch.object(nv,'_source_inputs',return_value={'source':'b'}):
            self.assertFalse(nv.status(self.run)['current'])
            self.assertEqual(nv.status(self.run)['status'],'STALE')

    def test_live_owned_job_can_be_cancelled_without_other_processes(self):
        directory,job=self.make_job()
        process=MagicMock()
        with patch.object(nv,'_owned_process',return_value=process),patch.object(nv,'_source_inputs',return_value={'source':'a'}):
            value=nv.cancel(self.run,'CASE')
        process.terminate.assert_called_once()
        self.assertEqual(value['job']['status'],'CANCELLED')
        self.assertTrue((directory/'cancel.request').is_file())

    def test_fast_child_completion_is_not_overwritten_by_start(self):
        process=MagicMock();process.pid=12345;process.poll.return_value=0
        def launch(command,**_kwargs):
            directory=self.run/nv.FOLDER/command[-1]
            job=nv._read(directory/'job.json')
            job.update(status='COMPLETED',pid=process.pid)
            nv._write(directory/'job.json',job)
            return process
        with patch.dict(nv._processes,{},clear=True),patch.object(nv,'capability',return_value={'supported':True}),patch.object(nv,'_source_inputs',return_value={'source':'a'}),patch.object(nv,'active_jobs',return_value=[]),patch.object(nv.subprocess,'Popen',side_effect=launch):
            result=nv.start(self.run,'CASE')
            self.assertEqual(result['status'],'COMPLETED')
            self.assertEqual(nv.status(self.run)['job']['status'],'COMPLETED')

    def test_worker_budget_is_checked_before_any_solver_assembly(self):
        import numpy as np
        from modules.m5_screening import coarse_fea
        directory,job=self.make_job()
        job.update(options=nv.DEFAULTS,case_id='CASE')
        nv._write(directory/'job.json',job)
        fake_memory=SimpleNamespace(rss=100*1024**2,peak_wset=100*1024**2)
        fake_process=SimpleNamespace(memory_info=lambda:fake_memory)
        from modules.downstream import common
        with patch.object(common,'source',return_value=(object(),object())),patch.object(nv,'_source_inputs',return_value={'source':'a'}),patch.object(nv.threading,'Thread'),patch('psutil.Process',return_value=fake_process),patch('psutil.virtual_memory',return_value=SimpleNamespace(available=10*1024**3)),patch.object(coarse_fea,'_mesh_c3d10',return_value=(np.zeros((10001,3)),np.zeros((1,10),dtype=int),{})),patch.object(coarse_fea,'run_coarse_c3d10_fea') as solver:
            nv._run_worker(self.run,job['id'])
        solver.assert_not_called()
        self.assertEqual(nv._read(directory/'job.json')['status'],'BUDGET_EXCEEDED')

    def test_inspect_never_starts_a_worker(self):
        with patch.object(nv,'capability',return_value={'supported':False}),patch.object(nv.subprocess,'Popen') as launch:
            value=nv.inspect(self.run,'CASE')
        launch.assert_not_called()
        self.assertEqual(value['convergence']['status'],'NOT_RUN')


if __name__=='__main__':
    unittest.main()
