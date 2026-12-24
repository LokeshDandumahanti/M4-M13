import unittest
from workbench.hotspot_diagnostics import diagnose


class HotspotDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.mesh = {'node_ids': [10, 20], 'vertices': [10.3, 0, 0, 4, 0, 0]}
        self.clamp = {'normal_axis': 2, 'center_mm': [0, 0, 1], 'plane_coordinate_mm': 0,
                      'radius_mm': 10, 'node_ids': [20], 'interface': 'fixture'}

    def test_peak_near_edge_preserves_raw_value(self):
        d = diagnose(self.mesh, [611, 12], [self.clamp], 1)
        self.assertEqual(d['status'], 'UNRESOLVED_CLAMP_EDGE_CONCENTRATION')
        self.assertEqual(d['raw_peak_MPa'], 611)
        self.assertFalse(d['nearest_rigid_clamp']['peak_in_coupled_set'])
        self.assertAlmostEqual(d['nearest_rigid_clamp']['edge_distance_mm'], .3)

    def test_peak_far_from_edge_has_no_singularity_claim(self):
        d = diagnose(self.mesh, [12, 611], [self.clamp], 1)
        self.assertEqual(d['status'], 'LOCATED')
        self.assertNotIn('warning', d)

    def test_offset_plane_does_not_match_radial_edge_alone(self):
        self.mesh['vertices'][2] = 5
        d = diagnose(self.mesh, [611, 12], [self.clamp], 1)
        self.assertEqual(d['status'], 'LOCATED')

    def test_missing_clamp_still_locates_raw_peak(self):
        d = diagnose(self.mesh, [611, 12], [], 1)
        self.assertEqual(d['node_id'], 10)
        self.assertEqual(d['status'], 'LOCATED')
