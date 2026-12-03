# Read-back v21: interrupts left enabled on a CPU that runs no partition (design)

**Status:** design and expectations, 2026-12-03, before any code.
Owner-approved as a next step of `../20261201-ready-after-setup/`
("Approve", 2026-12-03).

## Why

Row R3b of `../20261201-ready-after-setup/` parked CPU 3 after an ABORT:
its budget timer PPI 26 was turned off, but B's virtual timer PPI 27,
granted to B on CPU 3 and enabled by the replay, stayed enabled; read-back
reported CPU 3's assignment drift and its disabled PPI 26, and nothing
about PPI 27 [F]. `compare_gic` checks that granted interrupts are enabled
and that nothing ungranted is; it has no rule for a granted interrupt
still enabled on a CPU where HAVEN runs no partition [F]. Such an
interrupt can only fire into HAVEN on a parked CPU today, but it is state
the grant does not account for, and a later change that resumed a parked
CPU would inherit it [I].

## The rule [P]

Rule P (parked): for every CPU that the grant gives to a partition
(`gic.cpus`), that HAVEN's partition table (`cpu_partition`, read since
v10) says runs no partition, and that is not waiting for the guest's
CPU_ON (v12): each interrupt the grant lists for that CPU (`ppis`,
`haven_ppis`) that the GIC has enabled is a finding,
`("CPU n PPI i", "stale interrupt binding", "enabled on a CPU that runs no partition")`.
SPIs are not part of P: an SPI's target is checked by the existing
routing rules. The rule is skipped, with an observation, when the image
has no `cpu_partition`. It is a new function (`compare_parked`), called
beside `compare_gic`; nothing existing changes.

## Expectations

| Row | Check | Expected |
| - | - | - |
| W1 | unit tests | new tests: a parked CPU with a granted PPI enabled (finding), disabled (none from P), a HAVEN PPI enabled there (finding), a CPU that runs its partition (none), a waiting CPU (none), no table (skipped); every existing read-back test passes |
| W2 | the controls: scenario 1's six, scenario 2's three, `linux3`'s three, and B1's two-vCPU baseline (25 runs, the PPI 26 probe's b2 on `cortex-a72`) | no finding from P anywhere; verdicts as before |
| W3 | F4's probe of `../20261203-failed-setup-report/` (CPU 3 parked after ABORT) | 25 of 25: "CPU 3 PPI 27 ... stale interrupt binding" beside the drift and PPI 26 findings |
| W4 | F2's probe there (CPU 3's replay ran, then its budget start failed) | 25 of 25: the same PPI 27 finding [I: the replay enabled it]. F3's probe (the replay never ran): not predicted [?], since CPU 0 enables B's PPIs on CPU 3 before CPU_ON and QEMU's PSCI may or may not keep them |
| W5 | scenario 1's 99 cases (`v20-s1.json`), v20 against v21 | no verdict of M1 to M5 changes; no M6 or M7 verdict goes from pass to finding [I]; the new class may appear only in cases that are findings already (those where CPU 2 never ran HAVEN's set-up: C2-R11, R13, R31, R37) [?] |
| W6 | M6's median time over the 99 | within 0.1 s of v20's |
| W7 | trusted code | 0 lines (read-back only) |

W3 and W4 run after the failed-setup-report change merges, with its
probes. A row that does not hold is recorded before anything changes.

## Results (2026-12-03)

Code at `043bc19` (branch `feat/readback-v21`, PR #253, on `main` at
`9536f6a`). Campaign runs: scenario 1's six controls 47133820788,
scenario 2's three 47133827340, `linux3` 47133832805, and the 99 cases of
`v20-s1.json` at v21 (47133837114) against the same file at `main`
(47133842343, read-back v20, started within seconds of each other).
Probes: run 47133901857 on branch `probe/readback-v21` (`1a0763e`: v21's
read-back over the failed-setup-report code; not for merge).

| Row | Result |
| - | - |
| W1 | **Holds.** 8 new tests (`test_v21.py`): CPUs running their partitions, a parked CPU with its granted PPI 27 enabled, with nothing enabled, with HAVEN's PPI 26 enabled, a waiting CPU, a CPU granted to no partition, no table, the report. All 118 read-back tests pass (12 skipped without `dtc`, as before) [F]. |
| W2 | **Holds.** Scenario 1's six and scenario 2's three: 0 disagreements, no finding; `linux3`: the three controls pass, no finding from P (N3-W3's CPU 3, on request and never started, is a waiting CPU and is not judged), and the one disagreement is the stale N3-W1 M1 expectation that PR #249 amends (this branch predates it); B1's two-vCPU baseline (b2, `cortex-a72`): 25 of 25 exit 0, no finding, both B budgets active [F]. |
| W3 | **Holds.** 25 of 25 (CPU 3 delayed 2 s, parked after ABORT): "CPU 3 PPI 27 ... stale interrupt binding" beside CPU 3's assignment drift and its PPI 26, nothing else [F]. |
| W4 | **Holds, and the open part answered.** CPU 3's budget start made to fail: 25 of 25 the same three findings [F]. CPU 3's replay made to fail (the replay never ran): 25 of 25 the same three as well, so PPI 27 was enabled on CPU 3 without the replay: CPU 0's enable before CPU_ON survives QEMU's PSCI CPU_ON [F for the finding, I for the cause]. |
| W5 | **Holds.** No verdict of any method changes over the 99 cases; tallies M6 48 pass, 45 finding, 6 error and M7 51, 42, 6 in both runs; rule P's class appears in no case [F]. The four cases where CPU 2 never ran HAVEN's set-up (C2-R11, R13, R31, R37) did not gain it: where read-back reads CPU 2's GIC there, its PPI 27 is disabled ("missing interrupt binding", C2-R31) [F]. The three disagreements of both runs are the same and are v20's (C2-V3-S9 and C2-W21, both v20's intended detections, and C2-W08's M6 error, the stale expectation the repository triage noted) [F]. |
| W6 | **Does not hold.** M6 median 1.3 s at v21 against 1.0 s at `main` (98 runs each, max 41.0 s in both), against "within 0.1 s" [F]. Rule P is one loop over four CPUs' already-read GIC words, so +0.3 s is not its cost; the two runs differ in runners, and v19 against v20 moved by 0.1 s for a larger change [I]. The bound was tighter than CI's run-to-run variation; a fair test of read-back's cost needs repeated runs or a local timing [P]. |
| W7 | **Holds.** No change outside `tools/readback/` [F]. |

What v21 adds: the parked CPUs of the ready-after-setup and
failed-setup-report work now show the interrupt they keep enabled, and no
control or the 99 cases changed verdict.
