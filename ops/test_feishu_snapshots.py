"""Collector regressions using local fixture data only."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import collect_feishu as collector


class SheetTest(unittest.TestCase):
    def test_backup_reuse(self):
        token = "A"*27
        d = {}
        with TemporaryDirectory() as tmp, patch.object(collector, "_modified_time", return_value=None), \
                patch.object(collector.fd, "read_sheet", return_value=("name", "body")) as read:
            root = Path(tmp)
            def collect(day):
                return collector._read_one("sheet", token, token, "name", d, {}, root,
                                           datetime(2026, 12, day).timestamp(), None, None)
            self.assertEqual(collect(1), 0)
            first = d["saved"]
            self.assertIsNone(collect(2))
            self.assertEqual(d["saved"], first)
            self.assertIsNone(collect(2))
            self.assertEqual(read.call_count, 2)
            read.return_value = ("name", "changed")
            self.assertEqual(collect(3), 0)
            self.assertNotEqual(first, d["saved"])
            self.assertEqual(len(list(root.rglob("*.md"))), 2)
            self.assertTrue((root / first).read_text("utf-8").endswith("body\n"))
            read.return_value = ("renamed", "changed")
            self.assertEqual(collect(4), 0)
            self.assertEqual(len(list(root.rglob("*.md"))), 3)
            (root / d["saved"]).rename(root / "moved.md")
            self.assertEqual(collect(4), 0)
            self.assertTrue((root / d["saved"]).exists())


if __name__ == "__main__":
    unittest.main()
