# SPDX-License-Identifier: Apache-2.0
"""Tests of local_deps.py: the try bundle's read-back runs when copied the
way make-try-bundle.sh copies it (docs/methodology/stage2/20261115-r1-demo-bundle,
K1a)."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
spec = importlib.util.spec_from_file_location("local_deps", os.path.join(HERE, "local_deps.py"))
ld = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ld)
READBACK = os.path.join(REPO, "tools", "readback", "readback.py")


def runs_alone(files):
    """Copy `files` into an empty directory and run the first with --help."""
    with tempfile.TemporaryDirectory() as d:
        for f in files:
            shutil.copy(f, d)
        r = subprocess.run([sys.executable, os.path.basename(files[0]), "--help"], cwd=d,
                           capture_output=True, text=True)
        return r.returncode, r.stderr


class LocalDeps(unittest.TestCase):
    def test_readback_brings_its_modules(self):
        names = [os.path.basename(p) for p in ld.local_deps(READBACK)]
        self.assertEqual(names[0], "readback.py")
        self.assertIn("grant.py", names)
        self.assertIn("platforms.py", names)
        self.assertFalse([n for n in names if n.startswith("test_")])

    def test_readback_runs_from_the_copy(self):
        rc, err = runs_alone(ld.local_deps(READBACK))
        self.assertEqual(rc, 0, err)

    def test_the_old_copy_list_fails(self):
        # what make-try-bundle.sh copied until 2026-12-05
        old = [READBACK, os.path.join(REPO, "tools", "readback", "grant.py")]
        rc, err = runs_alone(old)
        self.assertNotEqual(rc, 0)
        self.assertIn("platforms", err)

    def test_bundle_uses_it(self):
        s = open(os.path.join(HERE, "make-try-bundle.sh"), encoding="utf-8").read()
        self.assertIn("local_deps.py", s)
        self.assertNotIn('cp "$REPO/tools/readback/readback.py"', s)


if __name__ == "__main__":
    unittest.main()
