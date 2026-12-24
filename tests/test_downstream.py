"""Numerical and traceability checks for the M9-M13 engineering workflows."""
from __future__ import annotations

import math
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

import numpy as np
from pydantic import ValidationError

from modules.downstream import common
from modules.downstream.contracts import Drawing, Fastener, Settings, Shop, Variable
from modules.downstream.drawing import monte_carlo, release
from modules.downstream.manufacturing import export_flat
from modules.downstream.optimisation import fit_surrogates
from modules.downstream.results import stress_hotspot


class SettingsTests(unittest.TestCase):
    def test_rejects_unsupported_options_instead_of_ignoring_them(self):
        for data in ({'unknown': True}, {'shop': {'kfactor': 0.4}},
                     {'optimisation': {'samples': 129}}, {'drawing': {'samples': 200001}}):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                Settings.model_validate(data)

    def test_bounds_and_nonfinite_values_cannot_enter_engineering_inputs(self):
        for data in ({'low': 1, 'high': 1}, {'low': 2, 'high': 1},
                     {'low': float('nan'), 'high': 2}, {'low': 1, 'high': float('inf')}):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                Variable.model_validate(data)
        for data in ({'k_factor': 0}, {'k_factor': 0.51}, {'stock_sheet_mm': [0,100]},
                     {'stock_sheet_mm': [100,float('inf')]}, {'springback_deg': -1}):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                Shop.model_validate(data)

    def test_a_dimension_change_requires_a_recorded_engineer_reference(self):
        values = {'approved_parameter_changes': {'thickness_mm': 3.0}}
        with self.assertRaises(ValidationError):
            Settings.model_validate(values)
        with self.assertRaises(ValidationError):
            Settings.model_validate({**values, 'change_engineer': '   ', 'change_reference': 'R-01'})
        settings = Settings.model_validate({**values, 'change_engineer': 'Engineer', 'change_reference': 'R-01'})
        self.assertEqual(settings.approved_parameter_changes['thickness_mm'], 3.0)

    def test_fastener_geometry_requires_positive_dimensions_and_a_source(self):
        good = {'reference': 'CAT-01', 'tool_radius_mm': 16, 'tool_reach_mm': 40}
        for change in ({'tool_radius_mm': 0}, {'tool_reach_mm': -1}, {'reference': ''}, {'approach': 0}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                Fastener.model_validate({**good, **change})

    def test_slot_stack_requires_a_valid_paired_length_and_axis(self):
        stack = MonteCarloTests.config(samples=1000).stacks[0].model_dump(mode='json')
        for change in ({'minimum_slot_length_mm':16}, {'slot_axis':[1,0,0]},
                       {'minimum_slot_length_mm':9,'slot_axis':[1,0,0]},
                       {'minimum_slot_length_mm':16,'slot_axis':[0,0,0]},
                       {'minimum_slot_length_mm':16,'slot_axis':[float('nan'),0,0]}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                Drawing.model_validate({'stacks':[{**stack,**change}]})

    def test_one_cad_feature_cannot_appear_twice_in_the_same_stack(self):
        stack = MonteCarloTests.config(samples=1000).stacks[0].model_dump(mode='json')
        with self.assertRaisesRegex(ValidationError,'only once'):
            Drawing.model_validate({'stacks':[stack,stack]})


class MonteCarloTests(unittest.TestCase):
    @staticmethod
    def feature(axis=(0,0,1), centre=(0,0,0), kind='bolt_hole'):
        return {'kind': kind, 'axis': axis, 'position_mm': centre, 'size_mm': 11.0}

    @staticmethod
    def config(**changes):
        stack = {'tag': 'hole', 'mate_centre_mm': [0,0,0], 'bracket_sigma_mm': 0.1,
                 'mate_sigma_mm': 0.1, 'minimum_hole_diameter_mm': 10.4,
                 'maximum_bolt_diameter_mm': 10.0, 'reference': 'capability data R1'}
        stack.update(changes.pop('stack', {}))
        return Drawing.model_validate({'samples': 100000, 'seed': 17, 'stacks': [stack], **changes})

    def test_matches_rayleigh_distribution_for_two_independent_position_axes(self):
        cfg = self.config()
        result = monte_carlo({'hole': self.feature()}, cfg)
        sigma = math.hypot(0.1, 0.1)
        analytical = 1 - math.exp(-(0.2**2)/(2*sigma**2))
        self.assertAlmostEqual(result['assembly_pass_probability'], analytical, delta=0.006)
        lo, hi = result['confidence_95']
        self.assertLess(lo, result['assembly_pass_probability'])
        self.assertGreater(hi, result['assembly_pass_probability'])

    def test_same_seed_reproduces_the_complete_stack_report(self):
        cfg = self.config(samples=2000)
        features = {'hole': self.feature()}
        self.assertEqual(monte_carlo(features, cfg), monte_carlo(features, cfg))

    def test_axial_offset_does_not_consume_radial_hole_clearance(self):
        cfg = self.config(stack={'mate_centre_mm': [0,0,20]}, samples=2000)
        result = monte_carlo({'hole': self.feature()}, cfg)
        self.assertEqual(result['holes'][0]['nominal_radial_offset_mm'], 0)
        other = self.config(stack={'mate_centre_mm': [20,0,0]}, samples=2000)
        self.assertEqual(monte_carlo({'hole': self.feature()}, other)['assembly_pass_probability'], 0)

    def test_hole_axis_rotation_preserves_the_radial_fit_distribution(self):
        cfg = self.config()
        vertical = monte_carlo({'hole': self.feature()}, cfg)
        horizontal = monte_carlo({'hole': self.feature(axis=(1,0,0))}, cfg)
        self.assertAlmostEqual(vertical['assembly_pass_probability'], horizontal['assembly_pass_probability'], delta=0.006)

    def test_zero_and_negative_clearance_never_pass_with_nonzero_scatter(self):
        for diameter in (10.0, 9.9):
            cfg = self.config(stack={'minimum_hole_diameter_mm': diameter}, samples=2000)
            result = monte_carlo({'hole': self.feature()}, cfg)
            self.assertEqual(result['assembly_pass_probability'], 0)
            self.assertEqual(result['status'], 'FAIL')

    def test_finite_sampling_cannot_claim_a_probability_beyond_its_confidence(self):
        cfg = self.config(samples=1000, stack={'minimum_hole_diameter_mm': 11.0,
                           'bracket_sigma_mm': 1e-5, 'mate_sigma_mm': 1e-5})
        result = monte_carlo({'hole': self.feature()}, cfg)
        self.assertEqual(result['assembly_pass_probability'], 1)
        self.assertLess(result['confidence_95'][0], cfg.minimum_assembly_probability)
        self.assertEqual(result['status'], 'FAIL')

    def test_missing_holes_and_slots_cannot_be_treated_as_round_hole_evidence(self):
        for features in ({}, {'hole': self.feature(kind='slot')}):
            with self.subTest(features=features), self.assertRaises(ValueError):
                monte_carlo(features, self.config(samples=1000))
        self.assertEqual(monte_carlo({}, Drawing())['status'], 'NOT_EVALUATED')

    def test_minimum_hole_size_cannot_exceed_its_nominal_cad_diameter(self):
        with self.assertRaises(ValueError):
            monte_carlo({'hole': self.feature()}, self.config(stack={'minimum_hole_diameter_mm': 12}))

    def test_shared_pattern_rotation_increases_error_away_from_the_datum_origin(self):
        cfg = self.config(relative_rotation_sigma_deg=1.0, stack={'mate_centre_mm':[100,0,0]})
        rotated = monte_carlo({'hole':self.feature(centre=(100,0,0))}, cfg)
        cfg2 = self.config(stack={'mate_centre_mm':[100,0,0]})
        fixed = monte_carlo({'hole':self.feature(centre=(100,0,0))}, cfg2)
        self.assertGreater(rotated['holes'][0]['p95_radial_error_mm'], fixed['holes'][0]['p95_radial_error_mm']*3)

    def test_invalid_cad_feature_axes_fail_explicitly_instead_of_producing_nan(self):
        for axis in ((0,0,0),(0,float('nan'),1),(float('inf'),0,1)):
            with self.subTest(axis=axis), self.assertRaisesRegex(ValueError,'axis is invalid'):
                monte_carlo({'hole':self.feature(axis=axis)},self.config(samples=1000))

    def test_capsule_slot_accepts_longitudinal_offset_and_rejects_transverse_offset(self):
        common_inputs={'minimum_slot_length_mm':16,'slot_axis':[1,0,0],
                       'bracket_sigma_mm':0.001,'mate_sigma_mm':0.001}
        feature={'hole':self.feature(kind='slot')}
        for offset in ([2,0,0],[-2,0,0]):
            cfg=self.config(samples=2000,stack={**common_inputs,'mate_centre_mm':offset})
            self.assertEqual(monte_carlo(feature,cfg)['assembly_pass_probability'],1)
        for offset in ([0,0.3,0],[3.2,0,0]):
            cfg=self.config(samples=2000,stack={**common_inputs,'mate_centre_mm':offset})
            self.assertEqual(monte_carlo(feature,cfg)['assembly_pass_probability'],0)

    def test_slot_axis_must_be_in_the_feature_plane_and_used_only_for_a_slot(self):
        stack={'minimum_slot_length_mm':16,'slot_axis':[0,0,1]}
        with self.assertRaisesRegex(ValueError,'hole plane'):
            monte_carlo({'hole':self.feature(kind='slot')},self.config(samples=1000,stack=stack))
        with self.assertRaisesRegex(ValueError,'round hole'):
            monte_carlo({'hole':self.feature()},self.config(samples=1000,stack={'minimum_slot_length_mm':16,'slot_axis':[1,0,0]}))

    def test_rotated_slot_uses_the_supplied_in_plane_long_axis(self):
        cfg=self.config(samples=2000,stack={'minimum_slot_length_mm':16,'slot_axis':[0,1,0],
                                          'mate_centre_mm':[0,2,0], 'bracket_sigma_mm':0.001,'mate_sigma_mm':0.001})
        self.assertEqual(monte_carlo({'hole':self.feature(kind='slot')},cfg)['assembly_pass_probability'],1)


class TraceabilityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.run = Path(self.temporary.name)
        self.inputs = {'m4_concepts/part.step': 'source-hash'}
        self.snapshot = patch.object(common, 'snapshot', return_value=self.inputs)
        self.snapshot_mock = self.snapshot.start()
        self.addCleanup(self.snapshot.stop)
        self.settings = Settings()
        common.write(self.run/'downstream_settings.json', self.settings.model_dump(mode='json'))
        self.artifact = self.run/'m11_downstream/flat.dxf'
        self.artifact.parent.mkdir()
        self.artifact.write_text('reviewable output', encoding='utf-8')

    def save(self, ready=True):
        return common.save_report(self.run,'M11',self.settings,
                                  {'review_ready':ready,'open_items':[] if ready else ['Missing K-factor']},
                                  [self.artifact])

    def test_approval_is_bound_to_the_reviewed_source_and_artifacts(self):
        value = self.save()
        self.assertTrue(common.current(self.run,value))
        common.review(self.run,'M11','approved','Engineer','REV-001')
        self.assertTrue(common.gate_current(self.run,'M11'))
        self.artifact.write_text('changed cut geometry',encoding='utf-8')
        self.assertFalse(common.current(self.run,value))
        self.assertFalse(common.gate_current(self.run,'M11'))
        with self.assertRaisesRegex(ValueError,'stale'):
            common.review(self.run,'M11','approved','Engineer','REV-002')

    def test_load_or_source_changes_invalidate_a_previously_approved_report(self):
        self.save()
        common.review(self.run,'M11','approved','Engineer','REV-001')
        self.snapshot_mock.return_value = {'m4_concepts/part.step':'a-new-hash'}
        self.assertFalse(common.gate_current(self.run,'M11'))

    def test_configuration_changes_invalidate_approval(self):
        self.save()
        common.review(self.run,'M11','approved','Engineer','REV-001')
        changed = self.settings.model_dump(mode='json')
        changed['shop']['k_factor'] = 0.42
        common.write(self.run/'downstream_settings.json',changed)
        self.assertFalse(common.gate_current(self.run,'M11'))

    def test_upstream_review_and_dependency_changes_invalidate_the_result(self):
        dependency = self.run/'m10_downstream/confirmation.json'
        common.write(dependency,{'selected':'part-a'})
        value = common.save_report(self.run,'M11',self.settings,{'review_ready':True},
                                   [self.artifact],[dependency])
        self.assertTrue(common.current(self.run,value))
        common.write(dependency,{'selected':'part-b'})
        self.assertFalse(common.current(self.run,value))

    def test_open_checks_can_be_returned_for_changes_but_cannot_be_approved(self):
        self.save(ready=False)
        with self.assertRaisesRegex(ValueError,'open items'):
            common.review(self.run,'M11','approved','Engineer','REV-001')
        common.review(self.run,'M11','needs_changes','Engineer','REV-001','Measure the K-factor')
        self.assertFalse(common.gate_current(self.run,'M11'))

    def test_reviews_require_identity_reference_and_a_known_decision(self):
        self.save()
        for decision,engineer,reference in [('approved','','REV-1'),('approved','Engineer',' '),
                                             ('release','Engineer','REV-1')]:
            with self.subTest(decision=decision,engineer=engineer), self.assertRaises(ValueError):
                common.review(self.run,'M11',decision,engineer,reference)

    def test_release_never_invokes_export_without_all_current_review_gates(self):
        with patch('modules.downstream.drawing.gate_current', return_value=False), \
             patch('modules.downstream.drawing.render_exports') as exporter:
            with self.assertRaisesRegex(ValueError,'M11'):
                release(self.run,'Engineer','REL-1')
            exporter.assert_not_called()


class FlatPatternTests(unittest.TestCase):
    def test_dxf_cut_contours_keep_blank_size_round_hole_and_slot(self):
        import ezdxf
        flat = {'panels':{'base':[(0,0),(20,0),(20,10),(0,10)]},'bends':[],
                'reliefs':[],'blank_mm':[20,10], 'holes':[
                    {'centre':[5,5],'diameter_mm':2},
                    {'centre':[14,5],'diameter_mm':2,'slot_ends':[[12,5],[16,5]]}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'flat.dxf'
            result = export_flat(flat,path)
            expected_area = 200 - math.pi - (8+math.pi)
            self.assertAlmostEqual(result['area_mm2'],expected_area,delta=0.005)
            self.assertEqual(result['cut_profile_components'],1)
            doc = ezdxf.readfile(path)
            self.assertEqual(doc.units,4)
            cuts = list(doc.modelspace().query('LWPOLYLINE[layer=="CUT"]'))
            self.assertEqual(len(cuts),3)
            self.assertTrue(all(entity.closed for entity in cuts))
            bounds = [(float(p[0]),float(p[1])) for entity in cuts for p in entity.get_points()]
            self.assertEqual(min(p[0] for p in bounds),0)
            self.assertEqual(max(p[0] for p in bounds),20)
            self.assertEqual(min(p[1] for p in bounds),0)
            self.assertEqual(max(p[1] for p in bounds),10)

    def test_adjacent_panels_and_bend_strips_are_one_cut_profile(self):
        flat = {'panels':{'a':[(0,0),(10,0),(10,10),(0,10)],
                          'b':[(12,0),(20,0),(20,10),(12,10)]},
                'bends':[{'tag':'bend','strip':[(10,0),(12,0),(12,10),(10,10)],
                           'line':[(11,0),(11,10)],'direction':'up','angle_deg':90}],
                'holes':[],'reliefs':[],'blank_mm':[20,10]}
        with tempfile.TemporaryDirectory() as directory:
            result=export_flat(flat,Path(directory)/'flat.dxf')
            self.assertEqual(result['cut_profile_components'],1)
            self.assertAlmostEqual(result['area_mm2'],200)


class NumericalReportTests(unittest.TestCase):
    def test_hotspot_uses_von_mises_and_keeps_element_and_integration_point(self):
        text = (' stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) for set BRACKET\n'
                '\n 5 1 100 0 0 0 0 0\n 9 2 0 0 0 100 0 0\n\n displacement summary\n')
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'case.dat'
            path.write_text(text,encoding='utf-8')
            result=stress_hotspot(path,'CASE-1')
            self.assertEqual(result['status'],'LOCATED')
            self.assertEqual(result['peak']['element'],9)
            self.assertEqual(result['peak']['integration_point'],2)
            self.assertAlmostEqual(result['peak']['von_mises_MPa'],math.sqrt(3)*100)

    def test_surrogate_error_is_out_of_sample_and_tracks_a_known_relation(self):
        from sklearn.exceptions import ConvergenceWarning
        x=np.linspace(0,1,8).reshape(-1,1)
        y=100+20*x[:,0]
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',ConvergenceWarning)
            models,errors=fit_surrogates(x,{'mass_g':y},seed=5)
        predicted,std=models['mass_g'].predict([[0.45]],return_std=True)
        self.assertAlmostEqual(float(predicted[0]),109,delta=0.3)
        self.assertGreaterEqual(float(std[0]),0)
        self.assertEqual(errors['mass_g']['samples'],8)
        self.assertGreater(errors['mass_g']['loo_rmse'],0)
        self.assertLess(errors['mass_g']['loo_rmse'],3)


if __name__=='__main__':
    unittest.main()
