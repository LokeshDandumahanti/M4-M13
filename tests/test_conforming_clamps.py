import json
from pathlib import Path
import unittest

import gmsh
import numpy as np

from core.project import load_project
from modules.m8_cae_prep.couplings import within_clamp, surfaces_in
from modules.m8_cae_prep.mesher import _partition_clamp_faces
from schemas.pipeline import TaggedRegion


class ConformingClamps(unittest.TestCase):
    def test_c7b_partition_preserves_volume_bounds_and_regions(self):
        root = Path(__file__).resolve().parents[1]
        source = root / 'examples/locator-tolerance-proposal/m4_concepts'
        metadata = json.loads((source / 'C7b_sloped_L_3p2_metadata.json').read_text())
        regions = {r['tag']: TaggedRegion.model_validate(r) for r in metadata['tagged_regions']}
        gmsh.initialize()
        try:
            gmsh.option.setNumber('General.Terminal', 0)
            gmsh.model.occ.importShapes(str(source / 'C7b_sloped_L_3p2.step'))
            gmsh.model.occ.synchronize()
            before = gmsh.model.getBoundingBox(-1, -1)
            vol = sum(gmsh.model.occ.getMass(*e) for e in gmsh.model.getEntities(3))
            count = _partition_clamp_faces(load_project().interfaces('fixed', 'loaded'), regions)
            self.assertEqual(count, 2)
            self.assertAlmostEqual(vol, sum(gmsh.model.occ.getMass(*e) for e in gmsh.model.getEntities(3)), places=6)
            np.testing.assert_allclose(before, gmsh.model.getBoundingBox(-1, -1), atol=1e-6)
            for tag in ('floor_pad_bottom', 'track_face_datum_A', 'floor_mount_hole', 'track_mount_hole'):
                self.assertTrue(surfaces_in(regions[tag]), tag)
            self.assertTrue(all(len(gmsh.model.getAdjacencies(2, tag)[0]) for _, tag in gmsh.model.getEntities(2)))
            circles = [tag for _, tag in gmsh.model.getEntities(1) if gmsh.model.getType(1, tag) in {'Circle', 'Ellipse'}
                       and abs(gmsh.model.occ.getMass(1, tag) - 20*np.pi) < 1e-5]
            self.assertGreaterEqual(len(circles), 2)
        finally:
            gmsh.finalize()

    def test_roundoff_boundary_is_included_but_outer_node_is_excluded(self):
        result = within_clamp(np.array([[10+1e-12, 0, 0], [10.001, 0, 0]]), [0, 0, 0], np.array([0, 0, 1]), 10)
        self.assertEqual(result.tolist(), [True, False])


if __name__ == '__main__':
    unittest.main()

