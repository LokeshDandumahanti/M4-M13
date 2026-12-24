"""HTTP routing guards for local numerical studies and file-only comparisons."""
from email.message import Message
from io import BytesIO
from pathlib import Path
import json
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.server import Handler


class VerificationRouteTests(unittest.TestCase):
    def handler(self, route, body=None):
        raw=json.dumps(body or {}).encode()
        headers=Message()
        headers['Host']='127.0.0.1:8876'
        headers['Content-Type']='application/json'
        headers['Content-Length']=str(len(raw))
        return SimpleNamespace(path=route,headers=headers,rfile=BytesIO(raw),
            server=SimpleNamespace(server_port=8876,lock=RLock(),launch_pipeline=Mock()),
            send_json=Mock(),log_error=Mock())

    def test_active_verification_blocks_source_pipeline_writes(self):
        handler=self.handler('/api/runs',{'mode':'demo'})
        with patch('workbench.numerical_verification.active_jobs',return_value=[{'status':'RUNNING'}]):
            Handler.dispatch(handler,'POST')
        handler.server.launch_pipeline.assert_not_called()
        self.assertEqual(handler.send_json.call_args.args[1],400)
        self.assertIn('verification',handler.send_json.call_args.args[0]['error'])

    def test_cancel_remains_available_during_active_job(self):
        handler=self.handler('/api/runs/example/numerical-verification/LC1',{'action':'cancel'})
        with patch('workbench.numerical_verification.active_jobs',return_value=[{}]), \
             patch('workbench.server.run_path',return_value=Path('/example')), \
             patch('workbench.numerical_verification.cancel',return_value={'status':'CANCELLED'}) as cancel:
            Handler.dispatch(handler,'POST')
        cancel.assert_called_once_with(Path('/example'),'LC1')
        self.assertEqual(handler.send_json.call_args.args[0]['status'],'CANCELLED')

    def test_inspection_stays_read_only_and_available(self):
        handler=self.handler('/api/runs/example/numerical-verification/LC1')
        with patch('workbench.server.run_path',return_value=Path('/example')), \
             patch('workbench.numerical_verification.inspect',return_value={'reaction_balance':{'status':'NOT_AVAILABLE'}}) as inspect, \
             patch('workbench.numerical_verification.start') as start:
            Handler.dispatch(handler,'GET')
        inspect.assert_called_once_with(Path('/example'),'LC1')
        start.assert_not_called()
        self.assertEqual(handler.send_json.call_args.args[0]['reaction_balance']['status'],'NOT_AVAILABLE')


if __name__=='__main__':
    unittest.main()
