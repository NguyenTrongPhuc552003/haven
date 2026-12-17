# A QEMU failure is not a finding: M2 and M4 (design and expectations)

Finding HT-05 of the independent review of 2026-12-13 (owner's records,
`STABILIZATION.md`). **[F]** observed, **[I]** inference, **[P]** proposal
or prediction.

## The problem [F]

The campaign (`tools/campaign/run_case.py`) scores each method per CPU: exit
0 is "pass", exit 1 is "finding" (the method found what the mutant broke),
any other exit is "error" (the method could not judge). M6 was fixed for
this earlier (`m6_verdict`: exit 1 without the findings it wrote is an
error). M2 and M4 were not:

- **M2**, `scripts/qemu/qemu-direct-check.sh`: when QEMU itself stops early
  with a non-zero status (it cannot start, it aborts, it runs out of
  memory), the markers are missing and the script exits 1: a finding.
- **M4**, `scripts/qemu/partition-b-check.py`: when QEMU stops while the
  script reads partition B's record over QMP, the read raises (a closed
  socket, an empty reply) and Python exits 1 with a traceback: a finding.
  A missing `guest_b_status` symbol also exits 1 (`SystemExit` with a
  message).

A finding counts as a killed mutant, so an emulator failure inflates the
kill rate of M2 and M4, the metric chapter 7 reports.

## The change [P]

- `qemu-direct-check.sh`: QEMU's own exit status is kept. When the markers
  are missing and QEMU exited by itself with a non-zero status, the script
  says so and exits 2. A guest that powers the machine off (QEMU exits 0)
  or hangs (QEMU still runs at the time limit) stays a finding: that is
  the hypervisor's behaviour.
- `partition-b-check.py`: a QMP failure (`OSError`, `ValueError`: closed
  or refused socket, bad reply) and a QEMU that exited by itself with a
  non-zero status before the checks passed both exit 2; so does a missing
  `guest_b_status`. Every other path is unchanged.
- `run_case.py` already maps exit 2 to "error" for M2 and M4; it is not
  changed.

## Expectations

| Row | Check | Expected |
| - | - | - |
| Q1 | `qemu-direct-check.sh` with a stand-in `qemu-system-aarch64` that exits 1 at once (unit test) | exit 2, "QEMU exited with status 1"; at `main`: exit 1 |
| Q2 | same, with a stand-in that runs and writes no marker (time limit 2 s) | exit 1 (finding), unchanged |
| Q3 | same, with a stand-in that exits 0 at once (power-off) | exit 1 (finding), unchanged |
| Q4 | `partition-b-check.py` with a stand-in that exits 1 at once | exit 2, "QEMU exited" or "QMP"; at `main`: exit 1 with a traceback |
| Q5 | `partition-b-check.py` with no `guest_b_status` in the symbol list | exit 2; at `main`: exit 1 |
| Q6 | CI's real boots (qemu-direct on cortex-a72 and max; partition B, TF-A) | pass, unchanged |
| Q7 | the campaign's `boot` scenario (controls) against its baseline | 0 verdict changes, 0 disagreements: no case of the current sets makes QEMU fail [P] |

## Results (pull request #291)

| Row | Result |
| - | - |
| Q1 | holds: exit 2, "QEMU exited with status 1 before the markers: cannot judge"; at `main` the same test gave exit 1 [F] |
| Q2 | holds: exit 1 [F] |
| Q3 | holds: exit 1 [F] |
| Q4 | holds: exit 2, no traceback; at `main`: exit 1 with a `FileNotFoundError` traceback after a 10 s wait for the QMP socket [F] |
| Q5 | holds: exit 2, "guest_b_status not found"; at `main`: exit 1 [F] |
| Q6 | holds: CI's qemu-direct boots (cortex-a72, max), the partition B checks, TF-A and Linux in partition A all pass [F] |
| Q7 | holds: controls, 6 of 6 cases against the baseline: 0 verdict changes, 0 finding-line changes, 0 disagreements (run 50086393335) [F] |

Q1 to Q5 ran locally (QEMU not needed: stand-ins) and in CI's qemu-direct
job.
