"""Unit and integration tests for HOMIE."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from homie import ApprovalProxyServer, HomieAgent, HomieConfig, NetworkGate, SandboxTools


class _EchoHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        body = b"hello-from-test-server"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TestHomieSandbox(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.sandbox = self.root / "sandbox"
        self.logs = self.root / "logs"
        self.gate = NetworkGate(approval_callback=lambda m, t: False)
        self.tools = SandboxTools(sandbox_dir=self.sandbox, net_gate=self.gate)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_file_crud_and_rename(self) -> None:
        res = self.tools.write_file("notes/hello.txt", "line1\nline2\n")
        self.assertTrue(res["ok"])

        listed = self.tools.list_files("notes")
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["entries"][0]["path"], "notes/hello.txt")

        read = self.tools.read_file("notes/hello.txt")
        self.assertTrue(read["ok"])
        self.assertIn("1: line1", read["content"])

        edited = self.tools.edit_file("notes/hello.txt", "line2", "line2_edited")
        self.assertTrue(edited["ok"])

        renamed = self.tools.rename_file("notes/hello.txt", "notes/renamed.txt")
        self.assertTrue(renamed["ok"])
        self.assertFalse((self.sandbox / "notes/hello.txt").exists())
        self.assertTrue((self.sandbox / "notes/renamed.txt").exists())

        deleted = self.tools.delete_file("notes/renamed.txt")
        self.assertTrue(deleted["ok"])
        self.assertFalse((self.sandbox / "notes/renamed.txt").exists())

    def test_path_jail_blocks_escape(self) -> None:
        outside = self.tools.execute_tool("read_file", {"path": "../secret.txt"})
        self.assertFalse(outside["ok"])
        self.assertIn("escapes sandbox", outside["error"])

        abs_attempt = self.tools.execute_tool("write_file", {"path": "/tmp/evil.txt", "content": "x"})
        self.assertFalse(abs_attempt["ok"])
        self.assertIn("Absolute paths", abs_attempt["error"])

    def test_run_command_inside_sandbox(self) -> None:
        res = self.tools.run_command("python3 -c \"open('out.txt','w').write('ok')\" && cat out.txt")
        self.assertTrue(res["ok"])
        self.assertEqual(res["stdout"].strip(), "ok")
        self.assertTrue((self.sandbox / "out.txt").exists())

    def test_network_gate_and_proxy_404_on_deny(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _EchoHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}/test"

        try:
            # 1. Direct http_request denied -> 404
            denied_res = self.gate.http_request(url)
            self.assertFalse(denied_res["ok"])
            self.assertEqual(denied_res["status"], 404)
            self.assertIn("404", denied_res["body"])

            # 2. Direct http_request allowed -> 200
            allow_gate = NetworkGate(approval_callback=lambda m, t: True)
            allowed_res = allow_gate.http_request(url)
            self.assertTrue(allowed_res["ok"])
            self.assertEqual(allowed_res["status"], 200)
            self.assertEqual(allowed_res["body"], "hello-from-test-server")

            # 3. Subprocess via ApprovalProxyServer denied -> 404
            with ApprovalProxyServer(self.gate) as proxy:
                proxied_tools = SandboxTools(
                    sandbox_dir=self.sandbox,
                    net_gate=self.gate,
                    proxy_url=proxy.proxy_url,
                )
                cmd = (
                    "python3 -c \"import urllib.request, urllib.error; "
                    f"urllib.request.urlopen('{url}')\""
                )
                proc_res = proxied_tools.run_command(cmd)
                self.assertFalse(proc_res["ok"])
                self.assertIn("404", proc_res["stderr"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_agent_loop_with_mock_llm(self) -> None:
        turns = iter(
            [
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "reasoning_content": "I should create a greeting file first.",
                                "content": "<think>Double checking path.</think>",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "write_file",
                                            "arguments": json.dumps(
                                                {"path": "hello.py", "content": "print('hi')\n"}
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Done creating hello.py.",
                            }
                        }
                    ]
                },
            ]
        )

        cfg = HomieConfig(sandbox_dir=self.sandbox, logs_dir=self.logs, max_steps=5)
        agent = HomieAgent(config=cfg, net_gate=self.gate, chat_fn=lambda _msgs: next(turns))
        messages = agent.run("Say hi in a python file.")

        self.assertTrue((self.sandbox / "hello.py").exists())
        self.assertEqual(messages[-1]["content"], "Done creating hello.py.")
        log_files = list(self.logs.glob("homie_*.jsonl"))
        self.assertEqual(len(log_files), 1)
        log_text = log_files[0].read_text(encoding="utf-8")
        self.assertIn("I should create a greeting file first.", log_text)
        self.assertIn("Double checking path.", log_text)


if __name__ == "__main__":
    unittest.main()
