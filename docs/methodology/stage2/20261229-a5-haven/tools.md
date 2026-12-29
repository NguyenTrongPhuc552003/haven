# A5 audit, read-back's tree check and the flake ledger (H5-1, H5-5)

Status: done 2026-12-29 (branch `a5-haven-tools`). Findings from the
independent read-only audit of HAVEN at 6cdceb0, fixed on top of f722c1e.
The EL2 and runner fixes of the same audit have their own records here
(`tcb.md`, `runners.md`).

Tags: [F] fact read from the tree or a run, [I] inference.

## H5-1: dt_check took any Normal region as RAM (medium)

**What was wrong [F].** `tools/readback/dt_check.py` built its RAM list
from every Normal region of the partition (R, RW, RX, RWX, shared or not)
and checked memory nodes and the initramfs against it. A memory node over
the shared page or an initramfs in partition A's read-only region passed.
The audit's tree (a memory node at 0x7100_0000 over A's read-only window of
the shared page, the initramfs at 0x7000_0000 in A's read-only region)
gave no finding against `../20261227-shared-page/grant-shared.json`.

**Fix.** Memory nodes and the initramfs must lie in writable (RW, RWX),
non-shared Normal regions. A range inside granted Normal memory that is
read-only or shared gets a new finding naming why, for example
`/memory@71000000: memory 0x71000000+0x200000 is shared and read-only
memory of partition 1, not writable RAM of its own`; a range outside
granted Normal memory keeps the old text ("not granted to partition N"), so
the existing tests and records keep their strings. Shared memory is
excluded even when writable: the kernel would take it as its own RAM while
another partition maps it [I]; the initramfs likewise, since Linux frees it
and reuses the pages.

**Test.** `RamKinds` in `tools/readback/test_dt_check.py` (needs dtc, as
the file's other tree tests): the audit's tree against grant-shared.json
gives exactly two findings (initramfs read-only; memory node shared and
read-only); with A's window made RW, the memory node is still refused as
shared; a tree with only A's own RAM gives none.

**Expected.** Two tests fail against the old dt_check.py (no findings);
all pass with the fix; the rest of `tools/readback`'s tests and
`../20261227-cluster-gpio/tree_check.py` unchanged.

**Observed [F].** Old dt_check.py: `test_shared_page_and_read_only_initrd`
and `test_writable_shared_is_not_ram_either` fail. With the fix: 22 of 22
in `test_dt_check.py`, the whole `tools/readback` discover run OK, and
`tree_check.py` PASS (T0, T1 as before).

## H5-5: the flake ledger missed job-less failures and counted fork runs (medium-low)

**What was wrong [F].** `scripts/ci/flake-ledger.py` classified a run by its
jobs, so a run that did not pass and had no jobs (startup_failure, from a
workflow file that does not parse) took the worst of nothing, "ok". It read
`actions/runs?branch=main`, which also returns pull_request runs from forks
whose own branch is named main.

**Fix.** `classify_run(jobs, conclusion)`: no jobs and a conclusion other
than success, skipped or neutral is a failure, listed as "no jobs
(<conclusion>)", except a cancelled run, which stays cancelled (a run
cancelled before GitHub made its jobs, by a newer push, is not a defect;
this keeps the ledger's rule that cancels are not failures). `on_main(run,
repo)`: only runs whose event is push, schedule or workflow_dispatch and
whose head repository is the repository being read are counted.

**Test.** `MainOnly` in `scripts/ci/test_flake_ledger.py`: a startup_failure
with zero jobs is a failure and exits 1; a cancelled one is cancelled; a
fork's pull_request run, a fork's push and a pull_request run from the
repository are not counted; push, schedule and workflow_dispatch are. The
existing fixtures now carry `head_repository`, as the API's runs do.

**Expected / observed [F].** Against the old flake-ledger.py two tests fail
(the job-less run is ok; the fork runs count); with the fix 7 of 7 pass.
Rows L5 and L6 added to `../20261227-flake-ledger/README.md`.
