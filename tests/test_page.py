"""Runs the tests of tests/page/, for the parts of the page that need no browser."""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_NODE = shutil.which("node")


def _node_version() -> int:
    if _NODE is None:
        return 0
    out = subprocess.run([_NODE, "--version"], capture_output=True, text=True, check=True).stdout
    return int(re.match(r"v(\d+)", out).group(1))


class TestPage(unittest.TestCase):
    @unittest.skipIf(_node_version() < 22, "needs Node.js 22, which loads web/js without a package")
    def test_modules_without_a_browser(self):
        tests = sorted(str(path) for path in (_ROOT / "tests" / "page").glob("*.test.mjs"))
        self.assertTrue(tests)
        run = subprocess.run([_NODE, "--test", *tests], capture_output=True, text=True, cwd=_ROOT)
        self.assertEqual(run.returncode, 0, run.stdout[-6000:] + run.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
