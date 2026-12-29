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


def mine(runs, repo):
    """The fixtures' runs as the API gives them: head_repository set."""
    return [dict(r, head_repository={"full_name": repo}) for r in runs]


class Ledger(unittest.TestCase):
    RUNS = {
        "o/a": [{"id": 1, "name": "macos", "event": "schedule", "conclusion": "failure", "status": "completed"},
                {"id": 2, "name": "macos", "event": "schedule", "conclusion": "success", "status": "completed"},
                {"id": 3, "name": "ci", "event": "push", "conclusion": "failure", "status": "completed"},
                {"id": 4, "name": "ci", "event": "push", "conclusion": None, "status": "in_progress"}],
        "o/b": [{"id": 5, "name": "ci", "event": "push", "conclusion": "success", "status": "completed"}],
    }
    RUNS = {repo: mine(runs, repo) for repo, runs in RUNS.items()}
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


class MainOnly(unittest.TestCase):
    """H5-5 (docs/methodology/stage2/20261229-a5-haven/tools.md)."""

    def run_ledger(self, runs, jobs):
        out = io.StringIO()
        rc = fl.ledger(["o/a"], lambda kind, *a: runs if kind == "runs" else jobs[a[1]], "2026-12-20", out)
        return rc, out.getvalue()

    def test_run_without_jobs_is_a_failure(self):
        # startup_failure: the workflow file did not parse, GitHub made no job
        runs = mine([{"id": 7, "name": "ci", "event": "push", "conclusion": "startup_failure",
                      "status": "completed"}], "o/a")
        rc, text = self.run_ledger(runs, {7: []})
        self.assertEqual(rc, 1, text)
        self.assertIn("| o/a | ci | 1 | 0 | 0 | 0 | 1 |", text)
        self.assertIn("o/a ci run 7: no jobs (startup_failure)", text)
        self.assertEqual(fl.classify_run([], "failure")[0], "failure")
        self.assertEqual(fl.classify_run([], "cancelled")[0], "cancelled")
        self.assertEqual(fl.classify_run([])[0], "ok")  # no conclusion given: as before

    def test_fork_pull_request_on_a_branch_named_main_is_ignored(self):
        runs = [{"id": 8, "name": "ci", "event": "pull_request", "conclusion": "failure", "status": "completed",
                 "head_repository": {"full_name": "fork/a"}},
                {"id": 9, "name": "ci", "event": "push", "conclusion": "failure", "status": "completed",
                 "head_repository": {"full_name": "fork/a"}},
                {"id": 10, "name": "ci", "event": "pull_request", "conclusion": "failure",
                 "status": "completed", "head_repository": {"full_name": "o/a"}}]
        jobs = {i: [job("t", "failure", [("t", "failure")])] for i in (8, 9, 10)}
        rc, text = self.run_ledger(runs, jobs)
        self.assertEqual(rc, 0, text)
        self.assertNotIn("| o/a | ci |", text)

    def test_main_events_count(self):
        runs = mine([{"id": i, "name": n, "event": e, "conclusion": "success", "status": "completed"}
                     for i, (n, e) in enumerate((("ci", "push"), ("nightly", "schedule"), ("rel", "workflow_dispatch")))],
                    "o/a")
        rc, text = self.run_ledger(runs, {})
        self.assertEqual(rc, 0, text)
        for n in ("ci", "nightly", "rel"):
            self.assertIn(f"| o/a | {n} | 1 | 1 | 0 | 0 | 0 |", text)


if __name__ == "__main__":
    unittest.main()
