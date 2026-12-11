"""Optional transport test using the installed Codex CLI and a fake Responses backend."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
from threading import Thread
import unittest

from scripts.agents.automation import codex_station as station


@unittest.skipUnless(os.environ.get("TEL99_TEST_CODEX_CLI") == "1", "requires Codex CLI and loopback")
class CodexResponsesTests(unittest.TestCase):
    def test_native_launch_and_resume(self):
        requests = []
        answer = "TEL99 boucle locale confirmée."
        item = {
            "id": "msg_test", "type": "message", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": answer, "annotations": []}],
        }
        usage = {
            "input_tokens": 11000, "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 7, "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 11007,
        }

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, body, bool(self.headers.get("Authorization"))))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                response_id = f"resp_test_{len(requests)}"
                frames = [
                    {"type": "response.created", "response": {
                        "id": response_id, "status": "in_progress", "output": [],
                    }},
                    {"type": "response.output_item.added", "item": item, "output_index": 0},
                    {"type": "response.output_text.delta", "delta": answer, "item_id": "msg_test",
                     "output_index": 0, "content_index": 0},
                    {"type": "response.output_item.done", "item": item, "output_index": 0},
                    {"type": "response.completed", "response": {
                        "id": response_id, "status": "completed", "output": [item], "usage": usage,
                    }},
                ]
                for frame in frames:
                    self.wfile.write(("data: " + json.dumps(frame) + "\n\n").encode())

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as state:
            root = Path(state)
            # Exercise the production process wrapper, with the original
            # Responses endpoint redirected to this protocol fixture only.
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                profile = station.Profile("local/station-qwen4", "ollama", "tel99-codex-qwen4:32k", 32768)
                cwd = root / "codex-private" / "workspaces" / "repo.with dots"
                cwd.mkdir(parents=True)
                home = root / "codex-home"
                home.mkdir()
                thread = None
                with station.coordination.local_inference_lease(
                    "ollama", state_root=root, probe_engines=False, wait_timeout=0,
                ) as reservation:
                    for prompt in ("Dis TEL99 OK.", "Continue la mission."):
                        command = [
                            arg.replace(":11434/v1", f":{server.server_port}/v1")
                            for arg in station.codex_command(profile, cwd, thread)
                        ]
                        # Bound this test, independently of production turn duration.
                        command = ["timeout", "25", *command]
                        code, output = station.execute(command, prompt, cwd, home, root, reservation["lease"])
                        status, meta, observed = station.observe(output, code)
                        self.assertEqual(status, "completed", output)
                        self.assertEqual(observed, answer)
                        if thread:
                            self.assertEqual(meta["thread_id"], thread)
                        thread = meta["thread_id"]
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(len(requests), 2)
        for path, body, authenticated in requests:
            self.assertEqual(path, "/v1/responses")
            self.assertEqual(body["model"], profile.model)
            self.assertFalse(authenticated)
        self.assertIn("Dis TEL99 OK.", json.dumps(requests[1][1]["input"], ensure_ascii=False))
