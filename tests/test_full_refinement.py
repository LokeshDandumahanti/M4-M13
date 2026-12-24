import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from workbench import full_refinement as fr
from workbench.full_refinement import comparisons


class FullRefinementTests(unittest.TestCase):
    def test_cli_keeps_legacy_default_and_accepts_explicit_partition(self):
        self.assertFalse(fr.cli_parser().parse_args(['source']).conforming_clamps)
        self.assertTrue(fr.cli_parser().parse_args(['source','--conforming-clamps']).conforming_clamps)

    def test_resume_refuses_mixed_methods(self):
        fr.check_meshing_method({},False)
        with self.assertRaisesRegex(ValueError,'Cannot mix'):
            fr.check_meshing_method({},True)
        fr.check_meshing_method({'meshing_method':'cad_imprinted_clamp_radii'},True)

    def test_prepare_propagates_option_and_records_link_metadata(self):
        class StopAfterMesh(Exception):pass
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source';source.mkdir()
            for sub in ('m4_concepts','m5_screening','m6_dfmea'):(source/sub).mkdir()
            fr.write(source/'m7_dvp/dvp_package.json',{'cae_load_cases':[{'load_case_id':'PER_STIFF_Z'}]})
            project=SimpleNamespace(sop={'mesh':{'global_size_mm':{'detailed_m8':2.0}}})
            for opt in (False,True):
                artifact=SimpleNamespace(parameters=SimpleNamespace(concept_id='part',inside_bend_radius_mm=3.2),tagged_regions=[])
                target=Path(folder)/str(opt)
                with patch('modules.downstream.common.source',return_value=(project,artifact)), \
                     patch('modules.m8_cae_prep.mesher.mesh_step_for_calculix',side_effect=StopAfterMesh) as mesher:
                    with self.assertRaises(StopAfterMesh):fr.prepare(source,target,2.0,'PER_STIFF_Z',conforming_clamps=opt)
                self.assertEqual(mesher.call_args.kwargs['conforming_clamps'],opt)
                self.assertEqual(fr.read(target/'full_refinement_parent.json')['meshing_method'],fr.meshing_method(opt))

    def test_run_propagates_option_and_records_study_and_level(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source';source.mkdir()
            mesh=Path(folder)/'mesh.inp';mesh.write_text('mesh')
            quality=SimpleNamespace(node_count=10,element_count=2,sop_deviations=[],sop_compliant=True)
            record={'solver_result':{'completed':True},'file':'evidence.json'}
            fields={'status':'FIELDS_AVAILABLE','fields':{'von_mises':{'values':[1.,2.]},'displacement':{'magnitude':[.1,.2]}},'provenance':{}}
            with patch.object(fr,'ROOT',Path(folder)),patch.object(fr,'prepare',return_value=(quality,{'dvp_id':'DVP'},mesh)) as prep, \
                 patch.object(fr,'solve_level',return_value=(record,0,[])),patch('workbench.simulation_view.view',return_value=fields):
                report=fr.run(source,[2.0],conforming_clamps=True)
            self.assertTrue(prep.call_args.kwargs['conforming_clamps'])
            self.assertEqual(report['meshing_method'],'cad_imprinted_clamp_radii')
            self.assertEqual(report['levels'][0]['meshing_method'],'cad_imprinted_clamp_radii')

    def level(self,index,value,peak=None):
        return {'index':index,'node_count':index*100,'element_count':index*80,'mesh_sha256':str(index),
            'metrics':{'max_displacement_mm':value,'von_mises_p99_MPa':value,'max_von_mises_MPa':value if peak is None else peak}}

    def test_peak_instability_cannot_be_hidden_by_stable_bulk_response(self):
        result=comparisons([self.level(1,100,100),self.level(2,101,125),self.level(3,102,160)])
        self.assertTrue(all(x['effective_refinement'] for x in result))
        self.assertTrue(all(x['relative_changes']['max_displacement_mm']<.05 for x in result))
        self.assertTrue(all(not x['within_tolerance'] for x in result))

    def test_identical_mesh_cannot_establish_refinement(self):
        a=self.level(1,100);b={**a,'index':2}
        result=comparisons([a,b])[0]
        self.assertFalse(result['effective_refinement'])
        self.assertFalse(result['within_tolerance'])

    def test_all_predeclared_quantities_must_meet_tolerance(self):
        result=comparisons([self.level(1,100),self.level(2,102),self.level(3,104)])
        self.assertTrue(all(x['within_tolerance'] for x in result))


if __name__=='__main__':unittest.main()
