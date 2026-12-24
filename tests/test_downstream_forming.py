from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from modules.downstream.contracts import Settings
from modules.downstream.forming import report_springback_estimate, search_parameter_fixes, springback_estimate


class SpringbackTests(unittest.TestCase):
    def calculate(self, **changes):
        return springback_estimate(**{'thickness_mm':3.2,'inside_radius_mm':3.2,'bend_angle_deg':90,
                                      'elastic_modulus_mpa':210000,'yield_stress_mpa':355,**changes})

    def test_integrated_stress_moment_matches_numerical_section_integration(self):
        result=self.calculate()
        y=np.linspace(-1.6,1.6,200001)
        stress=np.clip(210000*result['loaded_curvature_per_mm']*y,-355,355)
        expected=float(np.trapezoid(stress*y,y))
        self.assertAlmostEqual(result['moment_per_unit_width_N'],expected,places=6)

    def test_unloading_reaches_the_requested_final_radius_and_keeps_arc_length(self):
        result=self.calculate()
        final=1/result['final_neutral_radius_mm']
        loaded=result['loaded_curvature_per_mm']
        self.assertAlmostEqual(loaded-result['elastic_recovery_curvature_per_mm'],final)
        self.assertAlmostEqual(result['proposed_tool_rotation_deg']/loaded,90/final)
        self.assertGreater(result['overbend_deg'],0.6)
        self.assertLess(result['overbend_deg'],0.8)
        self.assertEqual(result['status'],'PROVISIONAL_ESTIMATE')
        self.assertTrue(any('R/t' in text for text in result['warnings']))

    def test_yield_radius_thickness_and_stiffness_change_the_estimate_consistently(self):
        baseline=self.calculate()['overbend_deg']
        self.assertGreater(self.calculate(yield_stress_mpa=500)['overbend_deg'],baseline)
        self.assertGreater(self.calculate(inside_radius_mm=6.4)['overbend_deg'],baseline)
        self.assertLess(self.calculate(thickness_mm=4)['overbend_deg'],baseline)
        self.assertLess(self.calculate(elastic_modulus_mpa=300000)['overbend_deg'],baseline)
        self.assertAlmostEqual(self.calculate(thickness_mm=6.4,inside_radius_mm=6.4)['overbend_deg'],baseline)

    def test_zero_bend_or_zero_yield_has_zero_overbend(self):
        self.assertAlmostEqual(self.calculate(bend_angle_deg=0)['overbend_deg'],0)
        self.assertAlmostEqual(self.calculate(yield_stress_mpa=0)['overbend_deg'],0)

    def test_invalid_or_nonfinite_inputs_are_rejected(self):
        for changes in ({'thickness_mm':0},{'inside_radius_mm':-1},{'elastic_modulus_mpa':0},
                        {'yield_stress_mpa':-1},{'bend_angle_deg':180},{'inside_radius_mm':math.inf},
                        {'yield_stress_mpa':30000}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.calculate(**changes)

    def test_report_compatibility_formula_reproduces_the_reported_c8_overbend(self):
        result=report_springback_estimate(thickness_mm=3.2,inside_radius_mm=3.2,bend_angle_deg=90,
                                          elastic_modulus_mpa=210000,yield_stress_mpa=355)
        self.assertEqual(round(result['overbend_deg'],2),0.31)
        self.assertAlmostEqual(result['proposed_tool_rotation_deg']*(3.2+1.6),
                               90*(result['predicted_final_inside_radius_mm']+1.6))
        self.assertIn('4aa683a',result['source'])
        self.assertEqual(result['status'],'PROVISIONAL_ESTIMATE')

    def test_report_formula_rejects_nonphysical_radius_ratio(self):
        with self.assertRaises(ValueError):
            report_springback_estimate(thickness_mm=1,inside_radius_mm=100,bend_angle_deg=90,
                                       elastic_modulus_mpa=1000,yield_stress_mpa=6)


class ParameterFixSearchTests(unittest.TestCase):
    def test_nearest_evaluated_valid_fix_is_proposed_without_mutating_the_base(self):
        original={'bolt':19.0}
        def evaluate(values):
            fail=[] if values['bolt']>=21.5 else ['hole_to_bend']
            return {'failures':fail,'unknown':[],'passed':not fail}
        result=search_parameter_fixes(original,{'bolt':(15,25,.5)},evaluate,budget=12)
        self.assertEqual(result['status'],'PROPOSAL_FOUND')
        self.assertEqual(result['proposals'][0]['changes'],{'bolt':21.5})
        self.assertEqual(original,{'bolt':19.0})
        self.assertLessEqual(result['evaluations'],12)

    def test_clearing_one_rule_but_failing_a_new_one_is_not_a_fix(self):
        def evaluate(values):
            return {'failures':['edge'] if values['x']>=1 else ['bend'], 'unknown':[], 'passed':False}
        result=search_parameter_fixes({'x':0.0},{'x':(-2,2,.5)},evaluate,budget=8)
        self.assertFalse(result['proposals'])
        self.assertTrue(any(t['status']=='REJECTED_REGRESSION' for t in result['trials']))

    def test_new_unmeasured_rule_cannot_count_as_a_successful_fix(self):
        def evaluate(values):
            return {'failures':[] if values['x'] else ['bend'],'unknown':['tool'] if values['x'] else [],'passed':bool(values['x'])}
        result=search_parameter_fixes({'x':0.0},{'x':(-1,1,.5)},evaluate,budget=4)
        self.assertFalse(result['proposals'])

    def test_search_is_deterministic_and_can_combine_partial_improvements(self):
        def evaluate(values):
            failures=[name for name in ('x','y') if values[name]<1]
            return {'failures':failures,'unknown':[],'passed':not failures}
        args=({'x':0.,'y':0.},{'x':(0,2,1),'y':(0,2,1)},evaluate)
        first=search_parameter_fixes(*args,budget=16)
        second=search_parameter_fixes(*args,budget=16)
        self.assertEqual(first,second)
        self.assertTrue(first['proposals'])
        self.assertEqual(first['proposals'][0]['changes'],{'x':1.0,'y':1.0})

    def test_no_failed_rule_does_not_search_arbitrary_unmeasured_dimensions(self):
        result=search_parameter_fixes({'x':1.},{'x':(0,2,.5)},lambda values:{'failures':[],'unknown':['shop'],'passed':False})
        self.assertEqual(result['status'],'NO_FAILED_RULES')
        self.assertEqual(result['evaluations'],0)


class SheetRangeIntegrationTests(unittest.TestCase):
    def test_every_c7b_feature_is_checked_not_only_the_aggregate_minimum(self):
        from modules.downstream.common import source,read
        from modules.downstream.manufacturing import per_feature_rule_rows
        saved=Path(__file__).resolve().parents[1]/'runs/c7b-full'
        if not saved.exists():self.skipTest('Saved C7b example is not installed.')
        project,artifact=source(saved)
        data=read(saved/'m4_concepts'/f'{artifact.parameters.concept_id}_features.json')
        rows=per_feature_rule_rows(artifact.parameters,data['features'],project)
        self.assertEqual(len(rows),19)
        self.assertTrue(all(row['status']=='PASS' for row in rows))
        self.assertTrue(all(row.get('feature') for row in rows))
        self.assertTrue(any(row.get('margin_mm')==0 for row in rows))

    def test_supported_c8_emits_both_draft_k_endpoints_and_calculated_springback(self):
        from modules.downstream.common import source
        from modules.downstream.manufacturing import generate
        root=Path(__file__).resolve().parents[1]
        saved=root/'runs/c8-nominal'
        if not saved.exists():self.skipTest('Saved C8 example is not installed.')
        project,artifact=source(saved)
        with tempfile.TemporaryDirectory() as name:
            run=Path(name)
            with patch('modules.downstream.manufacturing.source',return_value=(project,artifact)), \
                 patch('modules.downstream.manufacturing.save_report',side_effect=lambda run,stage,settings,data,files:data):
                result=generate(run,Settings())
            self.assertEqual(len(result['flat_range']),2)
            self.assertIsNone(result['flat'])
            self.assertFalse(result['review_ready'])
            self.assertLess(result['flat_range'][0]['blank_mm'][0],result['flat_range'][1]['blank_mm'][0])
            self.assertTrue((run/'m11_downstream/flat_pattern_k_low.dxf').is_file())
            self.assertTrue((run/'m11_downstream/flat_pattern_k_high.dxf').is_file())
            self.assertEqual(len(result['bend_allowances']),2)
            self.assertTrue(all(b['overbend_deg']>0 for b in result['bend_allowances']))
            self.assertEqual(result['rule_summary']['PASS'],26)
            self.assertTrue(all(round(b['overbend_deg'],2)==0.31 for b in result['bend_allowances']))


if __name__=='__main__':unittest.main()
