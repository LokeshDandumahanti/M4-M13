import unittest
from unittest.mock import patch
from modules.llm_client import query_ollama


class LocalNarratorRuntimeTests(unittest.TestCase):
    def test_bounded_context_and_gpu_offload_are_requested(self):
        with patch.dict('os.environ',{'VAIPER_DISABLE_LOCAL_AI':'0'}),patch('modules.llm_client.post_json',return_value={'response':'Ready.'}) as request:
            self.assertEqual(query_ollama('Facts only',model='local-test'),('Ready.',True))
        payload=request.call_args.args[1]
        self.assertEqual(payload['options']['num_gpu'],99)
        self.assertEqual(payload['options']['num_ctx'],2048)
        self.assertEqual(payload['options']['num_predict'],256)

    def test_missing_runtime_retains_offline_fallback(self):
        with patch.dict('os.environ',{'VAIPER_DISABLE_LOCAL_AI':'0'}),patch('modules.llm_client.post_json',side_effect=OSError('offline')):
            self.assertEqual(query_ollama('Facts only'),(None,False))

    def test_paused_local_ai_never_contacts_the_runtime(self):
        with patch.dict('os.environ',{'VAIPER_DISABLE_LOCAL_AI':'1'}),patch('modules.llm_client.post_json') as request:
            self.assertEqual(query_ollama('Facts only'),(None,False))
        request.assert_not_called()
