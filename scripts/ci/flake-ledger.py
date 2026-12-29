#!/usr/bin/env python3
"""A week of the ecosystem's runs on main: runner misses apart from failures.

Usage: flake-ledger.py [--days N] [--no-fail] OWNER/REPO...

About one macOS run in five ends red because no hosted runner was acquired
(the fourth audit, A4-X4): a red row in a run list no longer means a
failure. For each repository this reads the completed runs on main of the
last N days (default 7) and sorts every run that did not pass by its worst
job, with runner-retry.py's rule for a runner miss:

- runner miss: no steps, and GitHub's "not acquired by Runner" annotation;
- cancelled: cancelled without that annotation (a person, a newer push);
- failure: a step failed (or the job failed without a miss), or a run that
  did not pass has no jobs at all (startup_failure from a workflow file
  that does not parse; 20261229-a5-haven, H5-5), unless it was cancelled.

Only runs of main itself count: event push, schedule or workflow_dispatch,
from this repository. `actions/runs?branch=main` also returns
pull_request runs of forks whose branch is named main (H5-5).

It prints a Markdown table (for the job summary) and the failures, and
exits 1 when there is a failure, unless --no-fail
(docs/methodology/stage2/20261227-flake-ledger/README.md). It reads with
`gh api`, so GH_TOKEN must be set.
"""
import datetime
import json
import subprocess
import sys

NO_RUNNER = "not acquired by Runner"  # runner-retry.py's
RANK = {"ok": 0, "cancelled": 1, "runner miss": 2, "failure": 3}
MAIN_EVENTS = ("push", "schedule", "workflow_dispatch")


def on_main(run, repo):
    """Is the run one of main itself: pushed, scheduled or dispatched, in repo?"""
    head = (run.get("head_repository") or {}).get("full_name")
    return run.get("event") in MAIN_EVENTS and head == repo


def classify_job(job):
    """(kind, failed step) of one job of the jobs API, with "annotations"."""
    c = job.get("conclusion")
    steps = job.get("steps") or []
    if c in (None, "success", "skipped", "neutral"):
        return "ok", ""
    if not steps and any(NO_RUNNER in m for m in job.get("annotations", [])):
        return "runner miss", ""
    if c == "cancelled":
        return "cancelled", ""
    failed = next((s["name"] for s in steps if s.get("conclusion") == "failure"), "")
    return "failure", failed


def classify_run(jobs, conclusion=None):
    """(kind, [(job name, step)] of its failures) for a run's jobs. A run that
    did not pass and has no jobs (conclusion given) is a failure, or
    cancelled if it was cancelled: GitHub never started it."""
    if not jobs and conclusion not in (None, "success", "skipped", "neutral"):
        if conclusion == "cancelled":
            return "cancelled", []
        return "failure", [(f"no jobs ({conclusion})", "")]
    kinds = [(classify_job(j), j["name"]) for j in jobs]
    worst = max((k for (k, _), _ in kinds), key=RANK.get, default="ok")
    return worst, [(name, step) for (k, step), name in kinds if k == "failure"]


def gh(path):
    out = subprocess.run(["gh", "api", "--paginate", path], check=True, capture_output=True, text=True).stdout
    # --paginate concatenates one JSON document per page
    docs, dec, i = [], json.JSONDecoder(), 0
    while i < len(out):
        while i < len(out) and out[i].isspace():
            i += 1
        if i < len(out):
            doc, i = dec.raw_decode(out, i)
            docs.append(doc)
    return docs


def fetch(kind, repo, arg):
    """The real reader: kind "runs" (arg: since, YYYY-MM-DD) or "jobs" (arg: run id)."""
    if kind == "runs":
        return [r for d in gh(f"repos/{repo}/actions/runs?branch=main&created=>={arg}&per_page=100")
                for r in d["workflow_runs"]]
    jobs = [j for d in gh(f"repos/{repo}/actions/runs/{arg}/jobs?per_page=100") for j in d["jobs"]]
    for j in jobs:
        if not j.get("steps") and j.get("conclusion") not in (None, "success", "skipped"):
            notes = gh(f"repos/{repo}/check-runs/{j['id']}/annotations")
            j["annotations"] = [a.get("message", "") for d in notes for a in d]
    return jobs


def ledger(repos, read, since, out):
    """Writes the table and the failures to out; returns 1 on a failure."""
    rows, failures = [], []
    for repo in repos:
        per = {}
        for run in read("runs", repo, since):
            if run.get("status") != "completed" or not on_main(run, repo):
                continue
            row = per.setdefault(run["name"], {"runs": 0, "ok": 0, "runner miss": 0, "cancelled": 0, "failure": 0})
            row["runs"] += 1
            if run.get("conclusion") in ("success", "skipped", "neutral"):
                row["ok"] += 1
                continue
            kind, failed = classify_run(read("jobs", repo, run["id"]), run.get("conclusion"))
            row[kind] += 1
            if kind == "failure":
                what = ", ".join(f"{n} ({s})" if s else n for n, s in failed)
                failures.append(f"{repo} {run['name']} run {run['id']}: {what}")
        rows += [(repo, name, r) for name, r in sorted(per.items())]
    print(f"## Runs on main since {since}", file=out)
    print("", file=out)
    print("| Repository | Workflow | Runs | Passed | Runner misses | Cancelled | Failures |", file=out)
    print("|---|---|---|---|---|---|---|", file=out)
    for repo, name, r in rows:
        print(f"| {repo} | {name} | {r['runs']} | {r['ok']} | {r['runner miss']} | {r['cancelled']} | {r['failure']} |",
              file=out)
    print("", file=out)
    if failures:
        print("Failures (a step failed, not a runner miss):", file=out)
        for f in failures:
            print(f"- {f}", file=out)
    else:
        print("no failure: every red run was a runner miss or a cancel", file=out)
    return 1 if failures else 0


def main(argv):
    days, fail, repos = 7, True, []
    args = iter(argv)
    for a in args:
        if a == "--days":
            days = int(next(args))
        elif a == "--no-fail":
            fail = False
        else:
            repos.append(a)
    if not repos:
        print(__doc__, file=sys.stderr)
        return 2
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime("%Y-%m-%d")
    rc = ledger(repos, fetch, since, sys.stdout)
    return rc if fail else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
