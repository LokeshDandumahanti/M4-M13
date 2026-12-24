"""M10 correctness checks independent of expensive real CAD and finite elements."""
from __future__ import annotations

import tempfile
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from core.project import load_project
from modules.downstream.contracts import Settings, Variable
from modules.downstream.optimisation import (
    configured_variables, confirm_full, evaluate_endpoints, fit_surrogates,
    gauge_values, generate, physical_project, scatter_check,
)


class GaugeEndpointTests(unittest.TestCase):
    def test_gauge_endpoints_are_not_clamped_to_nominal_material_limits(self):
        self.assertEqual(gauge_values(3.2,.35),{'nominal':3.2,'minimum':2.85,'maximum':3.5500000000000003})
        self.assertAlmostEqual(gauge_values(2.1,.35)['minimum'],1.75)
        for thickness,tolerance in [(0,.35),(.3,.35),(3,float('nan')),(float('inf'),.3),(3,-.1)]:
            with self.subTest(thickness=thickness,tolerance=tolerance),self.assertRaises(ValueError):gauge_values(thickness,tolerance)

    def test_physical_range_copy_does_not_change_approved_nominal_project(self):
        project=load_project()
        original=list(project.material['thickness_range_mm'])
        adjusted=physical_project(project,3.55)
        self.assertEqual(project.material['thickness_range_mm'],original)
        self.assertEqual(adjusted.material['thickness_range_mm'],[original[0],3.55])
        self.assertIsNot(adjusted.requirements,project.requirements)

    def test_nominal_thin_structure_and_thick_mass_are_enforced(self):
        seen=[]
        def evaluator(state,gauge):
            seen.append((state,gauge))
            return {'status':'MASS_PASS' if state=='maximum' else 'ELIGIBLE',
                    'mass_pass':True,'dfm_pass':state!='maximum'}
        result,status=evaluate_endpoints(3.2,.35,evaluator)
        self.assertEqual(status,'ELIGIBLE')
        self.assertEqual(len(seen),3)
        self.assertFalse(result['maximum']['dfm_pass'])
        self.assertAlmostEqual(dict(seen)['maximum'],3.55)

    def test_failure_or_missing_mass_cannot_clear_endpoint_gate(self):
        for failed in ('minimum','nominal','maximum'):
            def evaluator(state,gauge):
                if state==failed:raise RuntimeError('geometry failed')
                return {'status':'ELIGIBLE','mass_pass':True}
            result,status=evaluate_endpoints(3.2,.35,evaluator)
            self.assertEqual(status,'FLAGGED')
            self.assertEqual(result[failed]['status'],'FAILED')

    def test_explicit_nominal_only_mode_does_not_invent_endpoint_results(self):
        result,status=evaluate_endpoints(3.2,.35,lambda *_:{'status':'ELIGIBLE'},robust=False)
        self.assertEqual(list(result),['nominal'])
        self.assertEqual(status,'ELIGIBLE')

    def test_report_profile_has_four_reported_variables_and_valid_bounds(self):
        project=load_project()
        cfg=SimpleNamespace(variables={},study_profile='report_c7b')
        variables=configured_variables(project,project.reference_concept(),cfg)
        self.assertEqual(set(variables),{'thickness_mm','side_flange_height_mm','side_flange_end_height_mm','bolt_from_web_mm'})
        self.assertEqual(variables['thickness_mm'].low,2.1)
        self.assertEqual(variables['thickness_mm'].high,3.2)
        self.assertEqual(variables['side_flange_height_mm'].low,35)
        self.assertEqual(variables['side_flange_height_mm'].high,50)
        self.assertEqual(variables['side_flange_end_height_mm'].low,8)
        self.assertEqual(variables['side_flange_end_height_mm'].high,20)
        self.assertEqual(variables['bolt_from_web_mm'].low,19.5)
        for pick in ('low','high'):
            project.concept({**project.reference_concept().model_dump(),**{k:getattr(v,pick) for k,v in variables.items()}})


class SurrogateValidationTests(unittest.TestCase):
    def test_five_fold_statistics_are_held_out_seeded_and_track_known_function(self):
        from sklearn.exceptions import ConvergenceWarning
        x=np.linspace(0,1,40).reshape(-1,1)
        y=220+30*x[:,0]
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',ConvergenceWarning)
            models,errors=fit_surrogates(x,{'mass_g':y},seed=19,folds=5)
        result=errors['mass_g']
        self.assertEqual(result['validation_folds'],5)
        self.assertEqual(result['samples'],40)
        self.assertEqual(result['cv_method'],'seeded_k_fold')
        self.assertGreater(result['cv_rmse'],0)
        self.assertLess(result['cv_rmse'],1)
        self.assertGreater(result['cv_r2'],.99)
        self.assertAlmostEqual(result['cv_rmse_percent_range'],result['cv_rmse']/30*100)
        # Large-study diagnostics are not mislabeled as leave-one-out results.
        self.assertIsNone(result['loo_rmse'])
        self.assertAlmostEqual(models['mass_g'].predict([[.4]])[0],232,delta=.1)

    def test_nonfinite_responses_are_rejected_before_fitting(self):
        with self.assertRaises(ValueError):fit_surrogates([[0],[.5],[1]],{'mass_g':[1,float('nan'),3]})

    def test_scatter_outside_training_domain_counts_as_unverified(self):
        class Constant:
            def predict(self,x,return_std=False):return np.full(len(x),25.),np.zeros(len(x))
        cfg=SimpleNamespace(seed=42,robustness_samples=500,thickness_sigma_mm=.2,yield_sigma_MPa=1.)
        chosen={'parameters':{'thickness_mm':3.2}}
        result=scatter_check(chosen,{'nominal:first_mode':Constant()},{'nominal:first_mode':{'cv_rmse':0}},
            ['thickness_mm'],np.array([3.]),np.array([3.2]),[('first_mode','>=',20)],cfg,['nominal'],300)
        self.assertGreater(result['outside_doe'],200)
        self.assertLess(result['passing_fraction'],.6)


class StudyWorkflowTests(unittest.TestCase):
    def test_full_confirmation_memory_failure_preserves_doe_result(self):
        project=SimpleNamespace(concept=lambda value:value)
        chosen={'full_parameters':{'thickness_mm':3.2,'concept_id':'C7b'},'endpoint_results':{'minimum':{'thickness_mm':2.85}}}
        with tempfile.TemporaryDirectory() as directory,patch('orchestrator.run_m4_to_m8_pipeline',side_effect=MemoryError('cannot allocate')):
            result=confirm_full(Path(directory)/'source',project,chosen,SimpleNamespace(robust_endpoints=True))
        self.assertFalse(result['all_numeric_checks_pass'])
        self.assertTrue(result['memory_limited'])
        self.assertEqual(result['confirmed_gauge'],'minimum')
        self.assertAlmostEqual(result['thickness_mm'],2.85)

    def test_40_sample_workflow_checks_true_endpoints_with_injected_fea(self):
        project=load_project()
        params=project.reference_concept()
        base=SimpleNamespace(parameters=params)
        settings=Settings()
        cfg=SimpleNamespace(**settings.optimisation.model_dump())
        cfg.samples=40;cfg.variables={'thickness_mm':Variable(low=2.9,high=3.2)}
        cfg.validation_folds=5;cfg.robust_endpoints=True;cfg.sheet_thickness_tolerance_mm=.35
        cfg.study_profile='custom';settings=SimpleNamespace(optimisation=cfg)
        calls=[]
        def cad(parameters,out,project):
            calls.append(parameters.thickness_mm)
            out.mkdir(parents=True,exist_ok=True)
            artifact=SimpleNamespace(parameters=parameters,mass_g=round(parameters.thickness_mm*80,3),step_path=str(out/'shape.step'))
            dfm=SimpleNamespace(passed=parameters.thickness_mm<=3.2,violations=[] if parameters.thickness_mm<=3.2 else ['thick radius'],unevaluated_checks=[])
            return artifact,dfm
        def screen(items,out,project):
            parameters=items[0][0].parameters
            t=parameters.thickness_mm
            score=SimpleNamespace(coarse_max_von_mises_MPa=30/t,coarse_first_mode_Hz=10*t,
                coarse_vertical_stiffness_kN_mm=3*t,coarse_fore_aft_stiffness_kN_mm=2*t,
                gate_status='ELIGIBLE',gate_checks=[])
            return SimpleNamespace(scores=[score])
        from sklearn.exceptions import ConvergenceWarning
        with tempfile.TemporaryDirectory() as directory,warnings.catch_warnings(),\
             patch('modules.downstream.optimisation.source',return_value=(project,base)),\
             patch('modules.m4_concepts.templates.generate_concept',side_effect=cad),\
             patch('modules.m5_screening.screener.screen_concepts',side_effect=screen),\
             patch('modules.downstream.optimisation.save_report',side_effect=lambda run,stage,settings,data,files:data):
            warnings.simplefilter('ignore',ConvergenceWarning)
            result=generate(Path(directory),settings)
        self.assertEqual(result['nominal_samples'],40)
        self.assertEqual(result['validation_folds'],5)
        self.assertEqual(len(result['trials']),41)
        self.assertEqual(len(calls),123)
        self.assertGreater(max(calls),3.2)
        self.assertGreaterEqual(result['successful_endpoint_samples'],40)
        self.assertIsNotNone(result['suggested_trial'])
        self.assertFalse(result['optimum_validated'])
        self.assertTrue(any('Maximum-gauge forming' in text for text in result['open_items']))


if __name__=='__main__':unittest.main()
