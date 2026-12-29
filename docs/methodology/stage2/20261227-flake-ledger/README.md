# The flake ledger: runner misses apart from failures (A4-X4, 2026-12-27)

**[F]** observed, **[I]** inference, **[P]** proposal.

**The problem [F].** The fourth audit (A4-X4) found that about one macOS run
in five, in all three repositories, ends red because no hosted runner was
acquired ("The job was not acquired by Runner of type hosted even after
multiple attempts"). The retry of 2026-12-19
(`20261219-runner-retry`) reruns only runs of a push to main, so the daily
scheduled macOS runs stay red. A red row in a run list no longer means a
failure, and a real one could hide among them.

**The change [P].**

- `scripts/ci/flake-ledger.py OWNER/REPO...` reads the completed runs on
  main of the last 7 days and sorts every run that did not pass by its worst
  job: **runner miss** (no steps and the "not acquired by Runner"
  annotation: `runner-retry.py`'s rule), **cancelled** (no such annotation),
  **failure** (a step failed). It prints a Markdown table and the failures
  (run id, job, step) and exits 1 when there is a failure.
- `.github/workflows/flake-ledger.yml`: Mondays 06:47 UTC (after the weekly
  deep checks) over HAVEN, KDAL and ELMOS, into the run's summary; read
  tokens only. Red means a step failed somewhere on main that week; a
  pull request shows the table without being held back (`--no-fail`).
- `test_flake_ledger.py` (in `ci.yml` and the workflow): the kinds, the
  worst-job rule, the table, and that misses alone stay green.

| Row | Check | Result |
|---|---|---|
| L1 | the kinds of one job | **holds**: success and skipped ok; no steps with the annotation a runner miss (cancelled or failure); without it cancelled; a failed step a failure with its name; cancelled after it started cancelled [F, local] |
| L2 | a run takes its worst job | **holds** [F, local] |
| L3 | table and exit | **holds**: counts per repository and workflow, a run in progress not counted, exit 1 with the failure listed [F, local] |
| L4 | runner misses and cancels alone | **holds**: exit 0, "no failure" [F, local] |
| L5 | a run that did not pass and has no jobs (2026-12-29, H5-5 of `../20261229-a5-haven/tools.md`) | **holds**: a startup_failure with zero jobs is a failure, listed as "no jobs (startup_failure)"; a cancelled one is cancelled. Before, it was "ok" [F, local] |
| L6 | only runs of main itself (same date) | **holds**: event push, schedule or workflow_dispatch from this repository; a fork's pull_request run on its own branch named main, a fork's push and a pull_request run are not counted [F, local] |
| L5 | the three repositories, 2026-12-20 to 2026-12-27 | **24 runner misses, 0 failures**: haven macOS 7 of 21, KDAL macOS 5 of 21, ELMOS macOS 11 of 26 and getting-started 1 of 1; every other workflow passed every run [F, local run with the owner's read token] |
| L6 | the workflow on its first scheduled run | (to fill) |
