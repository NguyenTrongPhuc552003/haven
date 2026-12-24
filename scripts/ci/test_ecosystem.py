# SPDX-License-Identifier: Apache-2.0
"""Tests of ecosystem.py check-workflow (docs/methodology/stage2/
20261114-console-drain, row C6). Standard library only."""
import contextlib
import json
import glob
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ecosystem  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
LOCK = {"kdal": {"commit": "0123456789abcdef0123456789abcdef01234567"},
        "elmos_sdk": {"tag": "linux-9.9-1", "digest": "sha256:" + "fedcba98" * 8,
                      "elmos_commit": "89abcdef0123456789abcdef0123456789abcdef"},
        "ci": {"runner": "ubuntu-24.04"}}
GOOD = """name: x
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: true
  # a comment between jobs
  boot:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: ./.github/actions/linux-partition
"""


class CheckWorkflow(unittest.TestCase):
    def run_check(self, *texts, lock=LOCK):
        """True if check-workflow passes on files holding TEXTS."""
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i, text in enumerate(texts):
                paths.append(os.path.join(d, f"w{i}.yml"))
                with open(paths[-1], "w") as f:
                    f.write(text)
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    ecosystem.check_workflow(lock, paths)
                except SystemExit:
                    return False
        return True

    def test_jobs(self):
        self.assertEqual([name for name, _ in ecosystem.jobs(GOOD)], ["build", "boot"])

    def test_good(self):
        self.assertTrue(self.run_check(GOOD))

    def test_literal_in_any_file(self):
        for literal in (LOCK["kdal"]["commit"], LOCK["kdal"]["commit"][:7], LOCK["elmos_sdk"]["tag"],
                        "fedcba9", LOCK["elmos_sdk"]["elmos_commit"][:7]):
            self.assertFalse(self.run_check(GOOD, f"# ref: {literal}\n"), literal)

    def test_other_runner(self):
        self.assertFalse(self.run_check(GOOD.replace("runs-on: ubuntu-24.04", "runs-on: ubuntu-26.04")))

    def test_runner_of_every_user(self):
        other = GOOD.replace("runs-on: ubuntu-24.04", "runs-on: ${{ matrix.os }}")
        self.assertFalse(self.run_check(GOOD, other))

    def test_no_user(self):
        self.assertFalse(self.run_check(GOOD.replace("./.github/actions/linux-partition", "./x")))

    def test_real_files(self):
        files = glob.glob(os.path.join(ROOT, ".github", "workflows", "*.yml"))
        files += glob.glob(os.path.join(ROOT, ".github", "actions", "*", "action.yml"))
        with contextlib.redirect_stdout(io.StringIO()):
            ecosystem.check_workflow(ecosystem.lock(), files)


class Canary(unittest.TestCase):
    """newest-tag and set-heads, the weekly canary's pins
    (docs/methodology/stage2/20261225-ecosystem-canary)."""

    def test_newest_tag_of_the_series(self):
        d = {"elmos_sdk": {"tag": "linux-6.18-9"}}
        tags = ["linux-6.18-5", "linux-6.18-10", "linux-6.18", "linux-6.19-30", "latest", "linux-6.18-9"]
        self.assertEqual(ecosystem.newest_tag(d, tags), "linux-6.18-10")

    def test_set_heads_rewrites_the_lock(self):
        d = {"kdal": {"commit": "0" * 40}, "elmos_sdk": {"tag": "linux-6.18-9", "digest": "sha256:" + "1" * 64,
                                                       "elmos_commit": "2" * 40, "run": 9}}
        with tempfile.TemporaryDirectory() as t:
            manifest = os.path.join(t, "manifest.json")
            with open(manifest, "w") as f:
                f.write('{"elmos_commit": "%s", "run": 12}' % ("3" * 40))
            lock = os.path.join(t, "lock.json")
            old, ecosystem.LOCK = ecosystem.LOCK, lock
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    ecosystem.set_heads(d, "4" * 40, "linux-6.18-12", "sha256:" + "5" * 64, manifest)
            finally:
                ecosystem.LOCK = old
            with open(lock) as f:
                new = json.load(f)
        self.assertEqual(new["kdal"]["commit"], "4" * 40)
        self.assertEqual((new["elmos_sdk"]["tag"], new["elmos_sdk"]["run"]), ("linux-6.18-12", 12))
        self.assertIn("(moved)", out.getvalue())
        self.assertEqual(d["kdal"]["commit"], "0" * 40)  # the pins read are not changed

    def test_set_heads_refuses_a_branch_name(self):
        d = {"kdal": {"commit": "0" * 40}, "elmos_sdk": {}}
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            ecosystem.set_heads(d, "main", "linux-6.18-9", "sha256:" + "1" * 64, "/nonexistent")


if __name__ == "__main__":
    unittest.main()
