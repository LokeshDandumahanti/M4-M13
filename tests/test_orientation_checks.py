import unittest
from modules.downstream.contracts import Assembly
from modules.downstream.orientation import orientation_checks,pattern_fits
import numpy as np


class OrientationTests(unittest.TestCase):
    def setUp(self):
        self.features={name:{'tag':name,'kind':kind,'position_mm':pos,'axis':[0,0,1],'size_mm':8}
                       for name,kind,pos in [('B','locating_hole',[2,-4,0]),('C','slot',[2,4,0])]}

    def test_mirror_swapped_pin_assignment_detects_wrong_hand(self):
        r=orientation_checks(self.features,['B','C'],[0,0,0],Assembly())
        mirror=r['checks'][1]
        self.assertEqual(mirror['status'],'FAIL')
        self.assertEqual(mirror['feature_assignment'],['C','B'])

    def test_declared_common_part_needs_reference(self):
        config=Assembly(same_part_left_right=True)
        self.assertEqual(orientation_checks(self.features,['B','C'],[0,0,0],config)['checks'][1]['status'],'FAIL')
        config.interchangeability_reference='approved common part drawing'
        self.assertEqual(orientation_checks(self.features,['B','C'],[0,0,0],config)['checks'][1]['status'],'ACCEPTED_INTERCHANGEABLE')

    def test_one_aperture_cannot_take_two_pins(self):
        f=[self.features['B']]
        self.assertFalse(pattern_fits(f,[[2,-4,0],[2,-4,0]],np.eye(3),[0,0,0],8)['fits'])

    def test_slot_long_axis_and_insufficient_clearance(self):
        f=[self.features['C']]
        self.assertTrue(pattern_fits(f,[[3,4,0]],np.eye(3),[0,0,0],8,{'C':10},{'C':[1,0,0]})['fits'])
        self.assertFalse(pattern_fits(f,[[2,4.1,0]],np.eye(3),[0,0,0],8,{'C':10},{'C':[1,0,0]})['fits'])
