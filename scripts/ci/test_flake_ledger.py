"""Rows L1 to L4 of docs/methodology/stage2/20261227-flake-ledger/README.md."""
import importlib.util
import io
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("flake_ledger", os.path.join(HERE, "flake-ledger.py"))
fl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fl)

MISS = ["The job was not acquired by Runner of type hosted even after multiple attempts"]


def job(name, conclusion, steps=(), annotations=()):
    return {"id": abs(hash(name + conclusion)) % 10**9, "name": name, "conclusion": conclusion,
            "steps": [{"name": s, "conclusion": c} for s, c in steps], "annotations": list(annotations)}


class Classify(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(fl.classify_job(job("a", "success", [("t", "success")])), ("ok", ""))
        self.assertEqual(fl.classify_job(job("a", "cancelled", (), MISS)), ("runner miss", ""))
        self.assertEqual(fl.classify_job(job("a", "failure", (), MISS)), ("runner miss", ""))
        self.assertEqual(fl.classify_job(job("a", "cancelled")), ("cancelled", ""))
        self.assertEqual(fl.classify_job(job("a", "failure", [("setup", "success"), ("go test", "failure")])),
                         ("failure", "go test"))
        # cancelled after it started (a newer push, a person): not a failure
        self.assertEqual(fl.classify_job(job("a", "cancelled", [("build", "cancelled")])), ("cancelled", ""))
        self.assertEqual(fl.classify_job(job("a", "skipped")), ("ok", ""))

    def test_run_takes_the_worst_job(self):
        jobs = [job("x", "cancelled", (), MISS), job("y", "failure", [("t", "failure")]), job("z", "success")]
        self.assertEqual(fl.classify_run(jobs)[0], "failure")
        self.assertEqual(fl.classify_run([job("x", "cancelled", (), MISS), job("z", "success")])[0], "runner miss")
        self.assertEqual(fl.classify_run([job("z", "success")])[0], "ok")


class Ledger(unittest.TestCase):
    RUNS = {
        "o/a": [{"id": 1, "name": "macos", "event": "schedule", "conclusion": "failure", "status": "completed"},
                {"id": 2, "name": "macos", "event": "schedule", "conclusion": "success", "status": "completed"},
                {"id": 3, "name": "ci", "event": "push", "conclusion": "failure", "status": "completed"},
                {"id": 4, "name": "ci", "event": "push", "conclusion": None, "status": "in_progress"}],
        "o/b": [{"id": 5, "name": "ci", "event": "push", "conclusion": "success", "status": "completed"}],
    }
    JOBS = {1: [job("mac", "cancelled", (), MISS)], 3: [job("vet", "failure", [("go vet", "failure")])]}

    def fetch(self, kind, *args):
        return self.RUNS[args[0]] if kind == "runs" else self.JOBS[args[1]]

    def test_table_and_exit(self):
        out = io.StringIO()
        rc = fl.ledger(["o/a", "o/b"], self.fetch, "2026-12-20", out)
        text = out.getvalue()
        self.assertEqual(rc, 1, text)  # a real failure on main
        self.assertIn("| o/a | macos | 2 | 1 | 1 | 0 | 0 |", text)
        self.assertIn("| o/a | ci | 1 | 0 | 0 | 0 | 1 |", text)  # the run in progress is not counted
        self.assertIn("| o/b | ci | 1 | 1 | 0 | 0 | 0 |", text)
        self.assertIn("o/a ci run 3: vet (go vet)", text)

    def test_runner_misses_alone_are_green(self):
        self.JOBS = {1: [job("mac", "cancelled", (), MISS)], 3: [job("vet", "cancelled")]}
        out = io.StringIO()
        self.assertEqual(fl.ledger(["o/a", "o/b"], self.fetch, "2026-12-20", out), 0, out.getvalue())
        self.assertIn("no failure", out.getvalue())


if __name__ == "__main__":
    unittest.main()
