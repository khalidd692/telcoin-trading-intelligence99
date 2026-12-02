import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import main


class DuplicateFinderTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup((temp := tempfile.TemporaryDirectory()).cleanup)
        self.root = Path(temp.name)

    def test_duplicates_by_contents_and_size(self):
        payloads = {"a": b"ab", "b": b"ab", "c": b"ba", "d": b"abc"}
        for name, payload in payloads.items():
            (self.root / name).write_bytes(payload)
        before = {name: (self.root / name).stat().st_mtime_ns for name in payloads}
        self.assertEqual(main.scan(self.root), {
            "groups": [{"size": 2, "sha256": hashlib.sha256(b"ab").hexdigest(), "paths": ["a", "b"]}],
            "errors": [],
        })
        self.assertEqual({name: (self.root / name).read_bytes() for name in payloads}, payloads)
        self.assertEqual({name: (self.root / name).stat().st_mtime_ns for name in payloads}, before)
        self.assertEqual({p.name for p in self.root.iterdir()}, set(payloads))

    def test_empty_directory_and_zero_byte_duplicates(self):
        self.assertEqual(main.scan(self.root), {"groups": [], "errors": []})
        for name in ("a", "b"):
            (self.root / name).touch()
        self.assertEqual(main.scan(self.root)["groups"][0]["size"], 0)

    def test_does_not_follow_file_or_directory_links_or_open_fifo(self):
        (self.root / "sub").mkdir()
        (self.root / "a").write_bytes(b"test")
        (self.root / "sub" / "b").write_bytes(b"test")
        (self.root / "link").symlink_to("a")
        (self.root / "linkdir").symlink_to("sub", target_is_directory=True)
        os.mkfifo(self.root / "fifo")
        self.assertEqual(main.scan(self.root)["groups"][0]["paths"], ["a", "sub/b"])
        with self.assertRaises(OSError):
            main.scan(self.root / "linkdir")

    def test_permission_error_yields_partial_report(self):
        if os.geteuid() == 0:
            self.skipTest("requires an unprivileged user")
        for name in ("good", "denied"):
            (self.root / name).write_bytes(b"matching")
        (self.root / "denied").chmod(0)
        report = main.scan(self.root)
        self.assertEqual(report["groups"], [])
        self.assertEqual([item["path"] for item in report["errors"]], ["denied"])

    def test_large_files_are_hashed_in_chunks(self):
        for name in ("a", "b"):
            with (self.root / name).open("wb") as stream:
                stream.seek(24 * 1024 * 1024)
                stream.write(b"x")
        self.assertEqual(main.scan(self.root)["groups"][0]["paths"], ["a", "b"])

    def test_cli_json_and_exit_codes(self):
        cmd = [sys.executable, "-B", str(Path(main.__file__))]
        for args, code in (([str(self.root)], 0), ([str(self.root / "absent")], 1), ([], 2)):
            result = subprocess.run(cmd + args, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, code)
            if code < 2:
                self.assertEqual(bool(json.loads(result.stdout)["errors"]), bool(code))
