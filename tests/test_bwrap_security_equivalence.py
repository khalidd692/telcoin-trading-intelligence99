"""Bubblewrap (bwrap) OS isolation equivalence verification tests (§5).

Verifies that when privileged Docker access is unavailable for an unprivileged Linux user,
TEL99's `bwrap --unshare-all` sandbox still strictly enforces:
1. External network isolation (--unshare-all)
2. Personal files (/home/khalid) and Windows partition (/mnt/tel99-windows) hidden
3. Secret/credential environment variables stripped
4. Host project files protected from writes & reserved dirs never mounted into sandbox
5. Fail-closed verification when sandbox backend is unavailable (never falls back to --no-sandbox)
6. Safe execution & unittest verification of generated Python code
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agents.automation import autonomous_project_runner as runner


class BwrapSecurityEquivalenceTests(unittest.TestCase):
    def setUp(self):
        ready, reason = runner.check_bwrap_sandbox_ready()
        if not ready:
            self.skipTest(f"bwrap unavailable: {reason}")

    def test_01_bwrap_network_home_windows_secrets_and_write_confinement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            (root / "state" / "secret_note.txt").write_text("do-not-mount", encoding="utf-8")
            (root / "app.py").write_text("VALUE = 99\n", encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests" / "test_iso.py").write_text(
                "import os, socket, unittest\n"
                "from pathlib import Path\n"
                "class TestBwrapIsolation(unittest.TestCase):\n"
                "    def test_no_external_network(self):\n"
                "        s = socket.socket(); s.settimeout(1.0)\n"
                "        with self.assertRaises(OSError):\n"
                "            s.connect(('1.1.1.1', 80))\n"
                "        s.close()\n"
                "    def test_personal_home_and_windows_hidden(self):\n"
                "        self.assertFalse(Path('/home/khalid').exists())\n"
                "        self.assertFalse(Path('/mnt/tel99-windows').exists())\n"
                "        self.assertFalse(Path('/work/proj/state').exists())\n"
                "    def test_secrets_stripped(self):\n"
                "        for k in ('GH_TOKEN', 'GROQ_API_KEY', 'OPENAI_API_KEY', 'TEL99_TEST_SECRET'):\n"
                "            self.assertNotIn(k, os.environ)\n"
                "    def test_src_read_only_and_host_unmodified(self):\n"
                "        with self.assertRaises(OSError):\n"
                "            Path('/src/escape.txt').write_text('x', encoding='utf-8')\n"
                "        Path('/work/proj/app.py').write_text('VALUE = -1\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"TEL99_BWRAP_SANDBOX": "1", "TEL99_TEST_SECRET": "sk-test123456"}):
                with mock.patch.object(runner, "check_docker_sandbox_ready", return_value=(False, "no docker")):
                    res = runner.verify_delivered_file(root, "tests/test_iso.py", require_sandbox=True)
                    self.assertTrue(res["ok"], res)
                    self.assertTrue(res["sandbox_used"], res)
            self.assertEqual((root / "app.py").read_text(encoding="utf-8"), "VALUE = 99\n")

    def test_02_bwrap_fails_closed_when_all_sandboxes_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"TEL99_BWRAP_SANDBOX": "1"}):
                with mock.patch.object(runner, "check_docker_sandbox_ready", return_value=(False, "no docker")):
                    with mock.patch.object(runner, "check_bwrap_sandbox_ready", return_value=(False, "no bwrap")):
                        v = runner.verify_delivered_file(root, "ok.py", require_sandbox=True)
                        self.assertFalse(v["ok"])
                        self.assertFalse(v["sandbox_used"])
                        self.assertIn("sandbox_unavailable", v["error"])

    def test_03_bwrap_post_build_unittest_suite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "calc.py").write_text(
                "def add(a: int, b: int) -> int:\n"
                "    if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, int) or not isinstance(b, int):\n"
                "        raise ValueError('int required')\n"
                "    return a + b\n",
                encoding="utf-8",
            )
            (root / "tests").mkdir()
            (root / "tests" / "test_calc.py").write_text(
                "import unittest\n"
                "from calc import add\n"
                "class TestCalc(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(2, 3), 5)\n"
                "        with self.assertRaises(ValueError):\n"
                "            add(True, 1)\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"TEL99_BWRAP_SANDBOX": "1"}):
                with mock.patch.object(runner, "check_docker_sandbox_ready", return_value=(False, "no docker")):
                    post = runner._run_post_build_verification(
                        root,
                        {"server_entry": None, "contracts": [{"target_file": "calc.py"}, {"target_file": "tests/test_calc.py"}]},
                        require_sandbox=True,
                    )
                    self.assertTrue(post["tests_ok"], post)
                    self.assertTrue(post["tests_sandbox_used"], post)


if __name__ == "__main__":
    unittest.main()
