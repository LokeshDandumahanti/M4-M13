import json
from pathlib import Path
import tempfile
import unittest
import numpy as np

from core.project import load_project
from modules.m4_concepts.templates import generate_concept
from modules.downstream.contracts import Assembly
from modules.downstream.orientation import orientation_checks, pattern_fits
from modules.m12_dfa.check import mistake_proofing
from core.features import Feature


class AsymmetricLocatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project=load_project()
        cls.folder=tempfile.TemporaryDirectory()
        cls.data={}
        root=Path(__file__).resolve().parents[1]
        original=json.loads((root/'examples/locator-tolerance-proposal/m4_concepts/C7b_sloped_L_3p2_metadata.json').read_text())['parameters']
        for offset in (0.,4.):
            params=cls.project.concept({**original,'concept_id':f'locator_{int(offset)}','locator_slot_x_offset_mm':offset})
            artifact,dfm=generate_concept(params,Path(cls.folder.name)/str(offset),project=cls.project)
            raw=json.loads(Path(artifact.step_path).with_name(params.concept_id+'_features.json').read_text())['features']
            cls.data[offset]=(artifact,dfm,{f['tag']:f for f in raw})

    @classmethod
    def tearDownClass(cls):cls.folder.cleanup()

    def config(self):
        return Assembly(locating_pin_diameter_mm=7.8,locating_pin_reference='Synthetic candidate nominal fixture for geometry regression',
                        slot_lengths_mm={'locating_slot_C':10.},slot_axes={'locating_slot_C':[1.,0.,0.]})

    def test_original_mirror_fits_and_corrected_mirror_and_reverse_fail(self):
        for offset in (0.,4.):
            features=self.data[offset][2]
            report=orientation_checks(features,['locating_hole_B','locating_slot_C'],[21.5,0,1.6],self.config())
            mirror=next(x for x in report['checks'] if x['orientation']=='mirror_left_right')
            self.assertEqual(mirror['can_fit_nominal_pins'],offset==0)
            if offset:
                self.assertEqual(report['status'],'PASS')
                self.assertTrue(all(x['best_assignment_margin_mm']<0 for x in report['checks']))
                legacy=mistake_proofing([Feature.model_validate(f) for f in features.values()],['floor_mount_hole','locating_hole_B','locating_slot_C'])
                self.assertFalse(legacy['mirror_fits']);self.assertFalse(legacy['turned_fits'])

    def test_correct_assembly_fits_with_positive_clearance_and_dfm_passes(self):
        artifact,dfm,features=self.data[4.]
        locating=[features[t] for t in ('locating_hole_B','locating_slot_C')]
        result=pattern_fits(locating,[f['position_mm'] for f in locating],np.eye(3),[21.5,0,1.6],7.8,{'locating_slot_C':10},{'locating_slot_C':[1,0,0]})
        self.assertTrue(result['fits']);self.assertAlmostEqual(result['best_assignment_margin_mm'],.1)
        self.assertTrue(dfm.passed,dfm.violations)
        self.assertEqual(artifact.bbox_mm,self.data[0.][0].bbox_mm)
        self.assertAlmostEqual(artifact.mass_g,self.data[0.][0].mass_g,places=2)
        self.assertEqual(features['locating_hole_B']['position_mm'][0],42.)
        self.assertEqual(features['locating_slot_C']['position_mm'][0],46.)


if __name__=='__main__':unittest.main()

