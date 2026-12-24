import math
import unittest
from modules.downstream.post_forming import PostFormingHole,evaluate,apply_post_forming
from modules.downstream.tolerance_chain import BendModel


class PostFormingTests(unittest.TestCase):
    def spec(self,**kw):
        return PostFormingHole(tag='track_mount_hole',fixture_sigma_mm=.04,
            machining_sigma_mm=.04,process_reference='Proposed capability requirement; unvalidated',**kw)

    def test_repeatable_matches_analytic_and_retains_customer_tolerance(self):
        a=evaluate(self.spec(),.5,200000,11,.9973)
        self.assertEqual(a,evaluate(self.spec(),.5,200000,11,.9973))
        self.assertEqual(a['position_diameter_mm'],.5)
        self.assertLess(abs(a['pass_probability']-a['analytic_pass_probability']),.0001)
        self.assertEqual(a['status'],'PASS')
        self.assertFalse(a['process_validated'])

    def test_worse_process_fails(self):
        spec=self.spec();spec.fixture_sigma_mm=.3
        self.assertEqual(evaluate(spec,.5,10000,11,.9973)['status'],'FAIL')

    def test_proposal_keeps_old_failure_and_bend_scatter(self):
        cfg=BendModel(post_forming_holes=[self.spec()])
        report={'holes':[{'tag':'track_mount_hole','status':'FAIL','pass_probability':.69673,
                         'position_diameter_mm':.5}], 'bend_sigmas_deg':{'floor':.25},'open_items':[]}
        apply_post_forming(report,cfg)
        self.assertEqual(report['holes'][0]['status'],'PROPOSED')
        self.assertEqual(report['holes'][0]['before_post_forming']['status'],'FAIL')
        self.assertEqual(report['bend_sigmas_deg']['floor'],.25)
        self.assertFalse(report['review_ready'])

    def test_pre_pierced_operation_rejected(self):
        with self.assertRaises(ValueError):evaluate(self.spec(operation='ream_existing'),.5,1000,11,.9973)
