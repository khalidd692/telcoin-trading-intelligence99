import os
from pathlib import Path
import tempfile
import unittest

from main import main


class CSVContract(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        old_cwd = Path.cwd()
        self.addCleanup(os.chdir, old_cwd)
        os.chdir(root.name)

    def verify(self, text):
        Path("data.csv").write_text(text, encoding="utf-8")
        return main()

    def test_legitimate_values_above_arbitrary_threshold(self):
        self.assertTrue(self.verify('id,description,amount\n101,"Test, valid",250.50\n102,Valid,42\n'))

    def test_distinct_rejection_causes(self):
        cases = (
            ("", "Empty header"),
            ("id,name\n", "CSV is empty"),
            ("id,name\n1\n", "Row length mismatch"),
            ("id,name\n1,ok\n1,ok\n", "Duplicate rows"),
            ("id,name\n1, \n", "Empty value"),
            ("id,id\n1,2\n", "Duplicate columns"),
            ("id,name\n1,\"unterminated\n", "Malformed CSV"),
        )
        for text, error in cases:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.verify(text)

    def test_explicit_required_columns(self):
        Path("data.csv").write_text("id,name\n1,ok\n", encoding="utf-8")
        self.assertTrue(main(required_columns=("id",)))
        with self.assertRaisesRegex(ValueError, "Missing required columns: date"):
            main(required_columns=("date",))

    def test_missing_file_is_distinct(self):
        with self.assertRaisesRegex(ValueError, "data.csv not found"):
            main()
