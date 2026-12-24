"""Visualization data tests use synthetic geometry, never project evidence."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest

from workbench import simulation_view as sim


POSITIONS = {1: (0, 0, 0), 2: (1, 0, 0), 3: (0, 1, 0), 4: (0, 0, 1)}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def nodal(node, values):
    return f" -1{node:10d}" + "".join(f"{value:12.5E}" for value in values) + "\n"


def block(name, rows, step=1, value=1):
    header = "  100CL  101" + f"{value:12.5E}{len(rows):12d}" + " "*20 + f"{0:2d}{step:5d}" + " "*10 + f"{1:2d}\n"
    components = ["D1", "D2", "D3"] if name == "DISP" else ["SXX", "SYY", "SZZ", "SXY", "SYZ", "SZX"]
    return header + f" -4  {name:<8}{len(components):5d}{1:5d}\n" + "".join(f" -5  {component:<8}    1    2    1    0\n" for component in components) + "".join(nodal(node, values) for node, values in rows.items()) + " -3\n"


def frd(displacement=0.003, second_frame=False, positions=None, missing_stress=False):
    points = positions or POSITIONS
    output = "    2C                             4                                     1\n" + "".join(nodal(node, values) for node, values in points.items()) + " -3\n"
    output += block("DISP", {node: (0, 0, displacement if node == 4 else 0) for node in points})
    output += block("STRESS", {node: (100, 0, 0, 0, 0, 0) for node in points if not (missing_stress and node == 4)})
    if second_frame:
        output += block("DISP", {node: (0, 0, 0) for node in points}, step=2, value=2)
    return output + " 9999\n"


class SimulationViewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.run = Path(self.temp.name) / "synthetic-run"
        self.mesh_dir = self.run / "m8_cae"
        self.mesh_dir.mkdir(parents=True)
        self.mesh = self.mesh_dir / "part_mesh.inp"
        self.mesh.write_text("*NODE\n" + "".join(f"{node}," + ",".join(map(str, xyz)) + "\n" for node, xyz in POSITIONS.items()) + "*ELEMENT,TYPE=C3D4\n1,1,2,3,4\n")
        self.sets = self.mesh_dir / "part_sets.inp"
        self.sets.write_text("*NSET,NSET=BASE,GENERATE\n1,3,1\n")
        self.deck = self.mesh_dir / "part_CASE.inp"
        self.deck.write_text("** MATERIAL_MODEL_STATUS: UNVALIDATED\n*INCLUDE,INPUT=part_mesh.inp\n*INCLUDE,INPUT=part_sets.inp\n*BOUNDARY\nBASE,1,3\n*STEP\n*STATIC\n*CLOAD\n4,3,100\n*END STEP\n")
        self.manifest = self.mesh_dir / "deck_manifest.json"
        self.manifest.write_text(json.dumps({"decks": [{"dvp_id": "ACT1", "load_case_id": "CASE", "deck": "m8_cae/part_CASE.inp", "analysis_type": "linear_static"}]}))
        self.result = self.deck.with_suffix(".frd")

    def tearDown(self):
        sim._surface.cache_clear()
        sim._read_input.cache_clear()
        sim._frd_index.cache_clear()
        sim._digest.cache_clear()
        self.temp.cleanup()

    def write_result(self, **kwargs):
        self.result.write_text(frd(**kwargs), encoding="ascii")
        newest = max(path.stat().st_mtime_ns for path in (self.mesh, self.sets, self.deck))
        os.utime(self.result, ns=(newest + 1_000_000, newest + 1_000_000))

    def test_real_mesh_preview_without_fabricated_fields(self):
        result = sim.view(self.run, "CASE")
        self.assertEqual(result["status"], "MESH_ONLY")
        self.assertEqual(result["fields"], {})
        self.assertEqual(len(result["mesh"]["triangles"]), 12)
        self.assertEqual(result["mesh"]["node_ids"], [1, 2, 3, 4])
        self.assertEqual(len(result["boundary"]["fixed"]), 3)
        self.assertEqual(result["boundary"]["loads"][0]["vector"], [0., 0., 100.])
        self.assertEqual(result["engineering_validity"], "EXPLORATORY_ONLY")

    def test_ascii_components_and_frame_isolation(self):
        self.write_result(second_frame=True)
        result = sim.view(self.run, "CASE")
        self.assertEqual(result["status"], "FIELDS_AVAILABLE")
        self.assertAlmostEqual(result["fields"]["displacement"]["max"], .003)
        for value in result["fields"]["von_mises"]["values"]:
            self.assertAlmostEqual(value, 100.)
        self.assertEqual(result["selected_frame"], 0)
        unloaded = sim.view(self.run, "CASE", 1)
        self.assertEqual(unloaded["frame"]["step"], 2)
        self.assertEqual(set(unloaded["fields"]), {"displacement"})
        self.assertEqual(unloaded["fields"]["displacement"]["max"], 0)
        with self.assertRaisesRegex(ValueError, "available simulation frame"):
            sim.view(self.run, "CASE", 20)

    def test_truncated_binary_partial_and_mismatched_fields_not_coloured(self):
        cases = [frd().replace(" -3\n 9999", " 9999"),
                 frd().replace(" 9999\n", ""),
                 "    2C\n\x00binary", frd(missing_stress=True),
                 frd(positions={**POSITIONS, 2: (1.2, 0, 0)})]
        for text in cases:
            with self.subTest(text=text[-30:]):
                self.result.write_bytes(text.encode("ascii"))
                time.sleep(.001)
                result = sim.view(self.run, "CASE")
                self.assertEqual(result["status"], "UNAVAILABLE_RESULTS")
                self.assertEqual(result["fields"], {})

    def test_source_changes_invalidate_surface_and_direct_results(self):
        old = sim.view(self.run, "CASE")
        self.mesh.write_text(self.mesh.read_text().replace("4,0,0,1", "4,0,0,2"))
        new = sim.view(self.run, "CASE")
        self.assertNotEqual(old["mesh"]["vertices"], new["mesh"]["vertices"])
        self.write_result()
        stamp = self.result.stat().st_mtime_ns + 10_000_000
        os.utime(self.deck, ns=(stamp, stamp))
        self.assertEqual(sim.view(self.run, "CASE")["status"], "STALE_RESULTS")

    def test_internal_tetrahedron_face_is_removed(self):
        text = self.mesh.read_text().replace("*ELEMENT", "5,0,0,-1\n*ELEMENT")
        self.mesh.write_text(text + "2,1,3,2,5\n")
        result = sim.view(self.run, "CASE")
        self.assertEqual(result["mesh"]["surface_triangle_count"], 6)

    def test_quadratic_tetrahedron_keeps_midside_surface_nodes(self):
        mids = {5:(.5,0,0),6:(.5,.5,0),7:(0,.5,0),8:(0,0,.5),9:(.5,0,.5),10:(0,.5,.5)}
        self.mesh.write_text("*NODE\n" + "".join(f"{node}," + ",".join(map(str, xyz)) + "\n" for node, xyz in {**POSITIONS, **mids}.items()) + "*ELEMENT,TYPE=C3D10\n1,1,2,3,4,5,6,7,8,9,10\n")
        result = sim.view(self.run, "CASE")
        self.assertEqual(result["mesh"]["surface_triangle_count"], 16)
        self.assertEqual(result["mesh"]["surface_node_count"], 10)

    def test_include_escape_rejected(self):
        self.deck.write_text("*INCLUDE,INPUT=../../outside.inp\n")
        with self.assertRaisesRegex(ValueError, "inside the selected run"):
            sim.view(self.run, "CASE")

    def make_recorded_result(self):
        self.write_result()
        plan = self.run / "m7_dvp/dvp_package.json"
        plan.parent.mkdir()
        plan.write_text('{"synthetic_test_plan":true}')
        evidence = self.run / "verification_evidence"
        evidence.mkdir()
        retained = evidence / "test-record.frd"
        self.result.replace(retained)
        record = {"id":"test-record", "run_id":self.run.name,"activity_id":"ACT1","source":"CALCULIX", "outcome":"EVALUATED",
                  "recorded_at":"2026-12-24T00:00:00Z","plan_sha256":digest(plan),
                  "inputs":[{"file":path.relative_to(self.run).as_posix(),"sha256":digest(path)} for path in (self.deck,self.mesh,self.sets)],
                  "output_files":[retained.relative_to(self.run).as_posix()],
                  "solver_result":{"completed":True,"return_code":0,"engineering_validity":"EXPLORATORY_UNVALIDATED_MATERIAL"}}
        record_path=evidence/'test-record.json'
        record_path.write_text(json.dumps(record))
        return record_path, record, retained

    def test_normal_app_retained_frd_uses_record_hashes_not_copy_mtime(self):
        path, record, retained = self.make_recorded_result()
        os.utime(retained, ns=(1,1))
        self.assertTrue(sim.cases(self.run)["cases"][0]["has_results"])
        result=sim.view(self.run,"CASE")
        self.assertEqual(result["status"],"FIELDS_AVAILABLE")
        self.assertEqual(result["provenance"]["evidence"]["id"],"test-record")
        self.assertEqual(result["engineering_validity"],"EXPLORATORY_UNVALIDATED_MATERIAL")
        self.deck.write_text(self.deck.read_text()+"** Changed source\n")
        changed=sim.view(self.run,"CASE")
        self.assertEqual(changed["fields"],{})
        self.assertEqual(changed["status"],"UNAVAILABLE_RESULTS")

    def test_failed_or_unmapped_assembly_evidence_never_supplies_contours(self):
        path, record, retained = self.make_recorded_result()
        for override in ({"solver_result":{"completed":False}}, {"working_load_assembly":{"review":"fixture"}}):
            with self.subTest(override=override):
                path.write_text(json.dumps({**record,**override}))
                result=sim.view(self.run,"CASE")
                self.assertEqual(result["fields"],{})
                self.assertEqual(result["status"],"UNAVAILABLE_RESULTS")


if __name__ == "__main__":
    unittest.main()
