from __future__ import annotations

import math
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from pydantic import ValidationError

from modules.downstream.tolerance_chain import (
    BendModel,BendSpec,analyse,coplanarity_values,datum_coordinates,
    derive_geometry,propagate,rotate,sample_errors,sigma_from_cpk,
)


class BendPhysicsTests(unittest.TestCase):
    def test_cpk_conversion_is_for_symmetric_half_tolerance(self):
        self.assertAlmostEqual(sigma_from_cpk(1,1.33),1/3.99)
        self.assertEqual(sigma_from_cpk(0,1.33),0)
        for half,cpk in [(-1,1.33),(1,0),(float('nan'),1.33),(1,float('inf'))]:
            with self.assertRaises(ValueError):sigma_from_cpk(half,cpk)

    def test_two_hinges_transport_child_with_parent(self):
        bends={b.id:b for b in [
            BendSpec(id='parent',origin_mm=(0,0,0),axis=(0,0,1),angle_deg=90),
            BendSpec(id='child',origin_mm=(1,0,0),axis=(0,1,0),angle_deg=90)]}
        errors={key:np.array([math.pi/2]) for key in bends}
        actual=propagate((2,0,0),['parent','child'],bends,errors)
        np.testing.assert_allclose(actual,[[0,1,-1]],atol=1e-12)

    def test_single_bend_small_angle_matches_analytic_lever_arm(self):
        rng=np.random.default_rng(42)
        sigma=1e-4
        angles=rng.normal(0,sigma,200000)
        moved=rotate(np.tile((100.,0,0),(len(angles),1)),(0,0,0),(0,1,0),angles)
        self.assertAlmostEqual(np.std(moved[:,2]),100*sigma,delta=.00005)
        self.assertLess(np.max(np.abs(np.linalg.norm(moved,axis=1)-100)),1e-10)

    def test_normals_ignore_hinge_translation(self):
        bend=BendSpec(id='b',origin_mm=(100,80,25),axis=(0,1,0),angle_deg=90)
        normal=propagate((0,0,1),['b'],{'b':bend},{'b':np.array([math.pi/2])},normal=True)
        np.testing.assert_allclose(normal,[[1,0,0]],atol=1e-12)

    def test_seeded_scatter_and_zero_tolerance_are_repeatable(self):
        b=BendSpec(id='b',origin_mm=(0,0,0),axis=(1,0,0),angle_deg=90)
        cfg=BendModel(samples=1000,seed=18)
        first=sample_errors([b],cfg,np.random.default_rng(cfg.seed))['b']
        second=sample_errors([b],cfg,np.random.default_rng(cfg.seed))['b']
        np.testing.assert_array_equal(first,second)
        zero=cfg.model_copy(update={'bend_angle_half_tolerance_deg':0})
        self.assertEqual(np.count_nonzero(sample_errors([b],zero,np.random.default_rng(0))['b']),0)

    def test_datums_remove_common_rigid_motion(self):
        a=np.array((0.,0,10));b=np.array((1.,-2,0));c=np.array((1.,2,0));point=np.array((8.,3,10));n=np.array((0.,0,1))
        expected=datum_coordinates(point,a,b,c,n)
        def moved(p):return rotate(np.tile(p,(3,1)),(0,0,0),(0,1,0),np.array([.01,.05,-.1]))+np.array((3.,8,1))
        actual=datum_coordinates(moved(point),moved(a),moved(b),moved(c),moved(n)-moved(np.zeros(3)))
        np.testing.assert_allclose(actual,np.tile(expected,(3,1)),atol=1e-12)

    def test_coplanarity_removes_a_common_plane_and_detects_one_foot_error(self):
        points=np.array([(0,0,0),(100,0,0),(0,100,0),(100,100,0)])
        heights=np.array([[1,3,-2,0],[0,0,0,1.]])
        values=coplanarity_values(heights,points)
        self.assertLess(values[0],1e-12)
        self.assertAlmostEqual(values[1],.5)

    def test_invalid_models_are_rejected(self):
        with self.assertRaises(ValidationError):BendSpec(id='b',origin_mm=(0,0,0),axis=(0,0,0),angle_deg=90)
        with self.assertRaises(ValidationError):BendModel(cpk=0)
        with self.assertRaises(ValidationError):BendModel(four_foot_centres_mm=[(0,0,0)]*4)
        with self.assertRaises(ValidationError):BendModel(feature_chains={'hole':['unknown']})
        b={'id':'b','origin_mm':(0,0,0),'axis':(0,1,0),'angle_deg':90}
        with self.assertRaises(ValidationError):BendModel(bends=[b,b])


class IntegrationTests(unittest.TestCase):
    def test_explicit_chain_checks_feature_position_and_four_independent_feet(self):
        features={
            'floor':{'kind':'bolt_hole','position_mm':(20,0,0),'axis':(0,0,1),'size_mm':11},
            'track':{'kind':'bolt_hole','position_mm':(-20,0,50),'axis':(0,0,1),'size_mm':10.5},
            'B':{'kind':'locating_hole','position_mm':(10,-10,0),'axis':(0,0,1),'size_mm':8},
            'C':{'kind':'slot','position_mm':(10,10,0),'axis':(0,0,1),'size_mm':8}}
        region=SimpleNamespace(tag='A',centroid_mm=(0,0,50),normal=(0,0,1),bbox_min_mm=(-10,-5,50),bbox_max_mm=(10,5,50))
        artifact=SimpleNamespace(tagged_regions=[region])
        interfaces=[SimpleNamespace(region_tag=tag,role=role) for tag,role in [('floor','fixed'),('track','loaded'),('B','datum'),('C','datum')]]
        project=SimpleNamespace(interfaces=lambda *roles:[i for i in interfaces if i.role in roles])
        cfg=BendModel(enabled=True,samples=10000,datum_a='A',datum_b='B',datum_c='C',datum_alignment='floor',
                      bend_angle_half_tolerance_deg=0,source_reference='TEST INPUT',approved_by='TEST REVIEW',
                      bends=[BendSpec(id='bend',origin_mm=(0,0,0),axis=(0,1,0),angle_deg=90)],
                      feature_chains={'floor':[],'track':['bend'],'A':['bend'],'B':[],'C':[]},
                      four_foot_centres_mm=[(0,0,0),(400,0,0),(0,400,0),(400,400,0)],mating_nut_position_diameter_mm=.1)
        stack=SimpleNamespace(tag='floor',minimum_hole_diameter_mm=11,maximum_bolt_diameter_mm=10)
        result=analyse(project,artifact,features,cfg,[stack])
        self.assertEqual(result['status'],'PASS')
        self.assertEqual(result['four_foot_coplanarity']['pass_probability'],1)
        self.assertTrue(all(row['pass_probability']==1 for row in result['holes']))
        noisy=cfg.model_copy(update={'bend_angle_half_tolerance_deg':10.})
        changed=analyse(project,artifact,features,noisy,[stack])
        self.assertEqual(next(h for h in changed['holes'] if h['tag']=='track')['status'],'FAIL')
        self.assertEqual(changed['four_foot_coplanarity']['status'],'FAIL')

    def test_c8_sheet_tree_derives_real_panel_chains(self):
        from modules.downstream.common import source,read
        run=Path('runs/c8-nominal')
        if not run.is_dir():self.skipTest('saved example not unpacked')
        project,artifact=source(run.resolve())
        features={f['tag']:f for f in read(run/'m4_concepts'/f'{artifact.parameters.concept_id}_features.json')['features']}
        bends,chains,coordinates,normals,method=derive_geometry(project,artifact,features,BendModel())
        self.assertEqual(len(bends),2)
        self.assertEqual(len(chains['track_mount_hole']),2)
        self.assertEqual(chains['floor_mount_hole'],[])
        self.assertIn('track_face_datum_A',normals)

    def test_original_c7b_method_is_available_and_reproduces_pdf_with_no_solves(self):
        from modules.downstream.common import ROOT
        from core.project import load_project
        from modules.downstream.tolerance_chain import reported_method
        src=ROOT/'runs/c7b-full'
        if not src.is_dir() or not (ROOT/'studies/seat_riser_tolerancing.yaml').is_file():self.skipTest('canonical study unavailable')
        with tempfile.TemporaryDirectory(dir=ROOT/'runs') as temp:
            run=Path(temp)
            (run/'m4_concepts').mkdir()
            (run/'m8_cae').mkdir()
            shutil.copy2(src/'m8_cae/mesh_report.json',run/'m8_cae/mesh_report.json')
            for path in (src/'m4_concepts').glob('C7b*'):
                shutil.copy2(path,run/'m4_concepts'/path.name)
            result=reported_method(run,load_project('seat_riser'),BendModel(enabled=True,method='report_c7b'))
            by_tag={row['tag']:row for row in result['holes']}
            self.assertAlmostEqual(by_tag['floor_mount_hole']['pass_probability'],.9997,delta=.001)
            self.assertAlmostEqual(by_tag['track_mount_hole']['pass_probability'],.697,delta=.01)
            self.assertEqual(by_tag['track_mount_hole']['status'],'FAIL')
            self.assertEqual(result['floor_bolt_fit']['floor_budget_dia_mm'],.528)
            self.assertEqual(result['samples'],200000)
            self.assertEqual(result['seed'],11)
            self.assertFalse(result['review_ready'])


if __name__=='__main__':unittest.main()
