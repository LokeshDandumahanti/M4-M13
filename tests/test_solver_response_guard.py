import unittest
from modules.m8_cae_prep.ccx_runner import invalid_solver_response


class SolverResponseGuardTests(unittest.TestCase):
    def test_loaded_zero_result_is_rejected(self):
        result=invalid_solver_response('*STEP\n*STATIC\n*CLOAD\n12,3,-250','',(0,0,0),0,[])
        self.assertEqual(result[0],'INVALID_ZERO_RESULT')

    def test_modal_and_unloaded_results_are_not_static_failures(self):
        self.assertIsNone(invalid_solver_response('*STEP\n*FREQUENCY\n10','',(0,0,0),0,[21]))
        self.assertIsNone(invalid_solver_response('*STEP\n*STATIC','',(0,0,0),0,[]))

    def test_nonzero_small_response_remains_valid(self):
        self.assertIsNone(invalid_solver_response('*CLOAD\n1,3,1','',(0,0,1e-20),1e-20,[]))

    def test_memory_and_nonfinite_results_are_rejected(self):
        self.assertEqual(invalid_solver_response('','out of memory',None,None,[])[0],'MEMORY_EXHAUSTED')
        self.assertEqual(invalid_solver_response('','',(0,float('nan'),0),0,[])[0],'INVALID_OUTPUT')

    def test_comment_load_does_not_trigger_guard(self):
        self.assertIsNone(invalid_solver_response('** *CLOAD\n** 1,3,100','',(0,0,0),0,[]))

    def test_nonzero_moment_is_a_loaded_case(self):
        result=invalid_solver_response('*STEP\n*STATIC\n*CLOAD\n12,5,150000','',(0,0,0),0,[],force_vector_N=(0,0,0))
        self.assertEqual(result[0],'INVALID_ZERO_RESULT')

    def test_body_force_uses_magnitude_rather_than_last_direction_component(self):
        loaded=invalid_solver_response('*STEP\n*STATIC\n*DLOAD\nALL,GRAV,9810,1,0,0','',(0,0,0),0,[])
        self.assertEqual(loaded[0],'INVALID_ZERO_RESULT')
        unloaded=invalid_solver_response('*STEP\n*STATIC\n*DLOAD\nALL,GRAV,0,0,0,-1','',(0,0,0),0,[])
        self.assertIsNone(unloaded)
