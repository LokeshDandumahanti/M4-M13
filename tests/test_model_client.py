"""Part data may only reach a model on this computer, unless the project says otherwise."""

from __future__ import annotations

import json
import os
import threading
import unittest
from copy import copy
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from core.project import load_project
from modules.agents.model_client import LocalOnlyError, ModelUnavailable, ask_json, require_local
from modules.llm_client import query_ollama
from workbench.assistant import answer

SCHEMA = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]}
ASK = [{"role": "user", "content": "part data"}]
OUTSIDE = ("https://openrouter.ai/api/v1", "http://192.168.1.20:8899/v1", "http://0.0.0.0:8899/v1",
           "http://localhost.example.com/v1", "http://127.0.0.1.example.com/v1",
           "http://127.0.0.1@example.com/v1", "http://example.com/127.0.0.1", "file:///c:/x", "localhost:8899", "")


def cloud_project():
    project = copy(load_project())   # load_project is cached, so change only a copy
    project.spec = project.spec.model_copy(update={"data_policy": "cloud_allowed"})
    return project


class Server(BaseHTTPRequestHandler):
    """A stand-in model server. ``reply`` is (status, headers, body)."""
    reply: tuple = ()
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append((self.path, body, self.headers.get("Authorization")))
        status, headers, text = type(self).reply
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def log_message(self, *args):
        pass


def completion(text: str, finish: str = "stop") -> tuple:
    return 200, {}, json.dumps({"choices": [{"message": {"content": text}, "finish_reason": finish}], "usage": {"total_tokens": 7}})


class LocalOnlyTests(unittest.TestCase):
    def test_projects_are_local_only_unless_they_say_otherwise(self):
        for name in ("seat_riser", "equipment_bracket"):
            self.assertEqual(load_project(name).spec.data_policy, "local_only")

    def test_only_this_computer_is_allowed(self):
        project = load_project()
        for url in ("http://127.0.0.1:8899/v1", "http://localhost:8899", "http://LOCALHOST/v1", "http://[::1]:8899/v1"):
            require_local(url, project)
        for url in OUTSIDE:
            with self.subTest(url), self.assertRaises(LocalOnlyError):
                require_local(url, project)
        with self.assertRaises(LocalOnlyError):
            require_local("https://openrouter.ai", None)
        require_local("https://openrouter.ai", cloud_project())

    def test_nothing_is_sent_to_a_refused_address(self):
        with patch("requests.sessions.Session.request") as send:
            for url in OUTSIDE[:-1]:
                with patch.dict(os.environ, {"VAIPER_LLM_BASE_URL": url, "OLLAMA_URL": url}):
                    with self.assertRaises(LocalOnlyError):
                        ask_json(ASK, SCHEMA, load_project())
                    self.assertEqual(query_ollama("part data"), (None, False))
            send.assert_not_called()

    def test_chat_does_not_use_openrouter_and_says_why(self):
        cloud = {"VAIPER_LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "test"}
        with patch.dict(os.environ, cloud), patch("requests.sessions.Session.request") as send:
            result = answer([{"role": "user", "content": "What stage builds the verification plan?"}], {}, load_project())
            send.assert_not_called()
        self.assertEqual(result["mode"], "fallback")
        self.assertIn("openrouter.ai was not contacted", result["reply"])
        self.assertIn("M7 builds the verification plan", result["reply"])


class ReplyTests(unittest.TestCase):
    def setUp(self):
        Server.seen = []
        self.server = HTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        # A proxy would see the part data, so it must be ignored.
        env = {"VAIPER_LLM_BASE_URL": self.url, "VAIPER_LLM_API_KEY": "k", "HTTP_PROXY": "http://127.0.0.1:9",
               "http_proxy": "http://127.0.0.1:9", "NO_PROXY": "", "no_proxy": ""}
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, reply: tuple):
        Server.reply = reply
        return ask_json(ASK, SCHEMA, load_project())

    def test_a_json_reply_is_returned_with_its_schema_sent(self):
        reply = self.ask(completion('{"a": 1}'))
        self.assertEqual((reply.data, reply.problem, reply.usage["total_tokens"]), ({"a": 1}, None, 7))
        path, body, key = Server.seen[0]
        self.assertEqual((path, key), ("/v1/chat/completions", "Bearer k"))
        self.assertEqual(body["response_format"]["json_schema"]["schema"], SCHEMA)

    def test_an_unusable_reply_has_no_data_and_a_reason(self):
        for text, finish, reason in (('{"a": 1', "length", "cut off"), ('{"a": 1}', "length", "cut off"),
                                     ("{'a'}", "stop", "not valid JSON"), ("[1]", "stop", "not a JSON object"),
                                     ("null", "stop", "empty"), ("", "stop", "not valid JSON")):
            with self.subTest(text=text, finish=finish):
                reply = self.ask(completion(text, finish))
                self.assertIsNone(reply.data)
                self.assertIn(reason, reply.problem)

    def test_a_redirect_is_not_followed(self):
        for status in (302, 307, 308):
            Server.seen = []
            with self.subTest(status), self.assertRaisesRegex(ModelUnavailable, "redirect"):
                self.ask((status, {"Location": f"http://localhost:{self.server.server_port}/elsewhere"}, ""))
            self.assertEqual([path for path, *_ in Server.seen], ["/v1/chat/completions"])

    def test_no_model_stops_instead_of_falling_back(self):
        for reply in ((500, {}, "no"), (200, {}, "not json"), (200, {}, "{}")):
            with self.subTest(reply), self.assertRaises(ModelUnavailable):
                self.ask(reply)
        with patch.dict(os.environ):
            del os.environ["VAIPER_LLM_BASE_URL"]
            with self.assertRaisesRegex(ModelUnavailable, "No model is set up"):
                ask_json(ASK, SCHEMA, load_project())


if __name__ == "__main__":
    unittest.main()
