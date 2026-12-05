# Read-back v21: interrupts left enabled on a CPU that runs no partition (design)

**Status:** design and expectations 2026-12-03, before any code (#252);
results 2026-12-03; independent review and v21a 2026-12-04, below.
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

## Independent review (2026-12-04)

A read-only agent that had not seen the work reviewed the code and this
record and recounted W2 to W6 from the job logs; its counts agree, and it
found the design rows byte-identical to #252 (nothing changed after the
fact). No blocker. Its points, and what is done:

| # | Point | Done |
| - | - | - |
| 1 | on a CPU that P judges, `compare_gic` still reports each granted PPI that is **disabled** as "missing interrupt binding", and P each one **enabled** as "stale": every granted PPI there is a finding whatever its state, and the clean state (all off) still has findings (W3 shows both, PPI 26 missing and PPI 27 stale) | v21a: on a CPU P judges, `compare_gic` no longer reports missing bindings; P is the rule there |
| 2 | P fires only where `compare_cpus` already reports the CPU's assignment drift, so it cannot change a verdict; W2's and W5's "no verdict changed" hold by construction | stated below: P is diagnostic detail on a CPU already found, not a new detection |
| 3 | the maintenance PPI (25, enabled by `hv_arch_phys_irq_cpu_init` before a park) is judged by no rule on a parked CPU: P reads `ppis` and `haven_ppis` only, and `compare_gic` exempts it | v21a: P also judges `maintenance_ppi` |
| 4 | "runs no partition" means HAVEN's table says 0; a CPU stopped by `HV_REQ_STOP` or a panicked CPU keeps its entry and P does not judge it | stated below as a limit |
| 5 | W3 and W4 ran on the failed-setup-report branch before its review changes and merge (`1a0763e` stacks v21 on `5505a35`), against this design's "after the change merges"; the B1 baseline too | recorded as a deviation; rerun at `main` with #251 (v21a's rows) |
| 6 | W4's F3 probe refutes the design's "[I: the replay enabled it]" and the Why's "enabled by the replay": PPI 27 was enabled without the replay. That CPU 0's enable survives CPU_ON was seen only under QEMU's built-in PSCI | withdrawn below; the claim is limited to QEMU's PSCI |
| 7 | tests missing: a parked CPU 0, the maintenance PPI, P together with `compare_gic`, waiting as `compare_cpus` decides it, `served` shorter than the GIC's CPUs, a CPU running the wrong partition | v21a adds them |
| 8 | W6: "does not hold" is right; the reading is fair but under-evidenced: P's cost measured directly is about 2.5 us a call; S1's six controls had M6 medians of 0.8, 1.3, 1.3 and 0.8 s in four runs (47118859379, 47121273440, 47132202369, 47133820788), so CI's run-to-run spread is larger than the 0.1 s bound, which also equals the summary's display resolution | the cost is measured in v21a (A6); the bound's lesson recorded |
| 9 | nits: the status line; W2's "waiting CPU, not judged" is from the code [I], not [F]; 25 runs of a deterministic QEMU are not 25 independent samples; a CPU between CPU_ON and its table entry could read as "stale" when it is "not yet" (an early read point only, where drift fires too) | done; the last two stated as limits |

**Corrections to the results above.** W2's `linux3` sentence: N3-W3's
CPU 3 is a waiting CPU and not judged [I, from the code]. W4: the
design's "[I: the replay enabled it]" and the Why's "enabled by the
replay" are withdrawn: with the replay seeded to fail, PPI 27 was enabled
on CPU 3 all the same, so it was enabled before (CPU 0 enables B's PPIs on
CPU 3 before CPU_ON) and kept by QEMU's built-in PSCI [F for QEMU's PSCI;
TF-A's power-on path not run]. The results of W3, W4 and the B1 baseline
were taken on the failed-setup-report branch before its review changes
(a deviation from "after the change merges").

**What v21 is, after the review.** Rule P cannot change a verdict: it
fires only on a CPU whose assignment drift `compare_cpus` already reports.
It says what that CPU kept enabled. "Runs no partition" means HAVEN's
table entry is 0; a CPU stopped by request or by a panic keeps its entry
and is not judged.

### v21a: expectations, before its code

Changes: on a CPU P judges, `compare_gic` stops reporting missing
bindings; P also judges `maintenance_ppi`; the tests of point 7.

| Row | Check | Expected |
| - | - | - |
| A1 | unit tests | the new tests pass (a parked CPU 0, the maintenance PPI, P with `compare_gic` on a parked CPU: no "missing", the waiting set from `compare_cpus`, `served` shorter than the GIC's CPUs, a CPU running the wrong partition: drift, not P); every existing read-back test passes |
| A2 | the controls of W2 (scenario 1's six, scenario 2's three, `linux3`, B1's b2 baseline at `main`) | as W2: no finding from P; verdicts as before |
| A3 | the failed-setup probes at `main` with v21a: delay-2s-parked (F4), fail3-budget (F2), fail3-irq (F3), 25 each | in 25 of 25 of each: CPU 3's assignment drift and "CPU 3 PPI 27 ... stale interrupt binding"; no "CPU 3 PPI 26 ... missing interrupt binding" any more; "CPU 3 PPI 25 ... stale" where the maintenance PPI was left enabled, which `hv_arch_phys_irq_cpu_init` does before each of these parks [I: from the code, the bit not yet read] |
| A4 | scenario 1's 99 cases, v20 (`main`) against v21a | no verdict of any method changes [I, by construction: point 2]; findings of class "missing interrupt binding" disappear only on CPUs that also have assignment drift |
| A5 | trusted code | 0 lines |
| A6 | P's cost | measured locally with `timeit` on B1's four CPUs: under 10 us a call; no CI timing row (CI's spread is wider than the effect) |

### v21a: results (2026-12-05)

Code at `c5ba594` (`feat/readback-v21` with `main` at `90c33dd` merged
in, so with the failed-setup report). Campaign runs at `c5ba594`:
scenario 1's six controls 47374756083, scenario 2's three 47374762613,
`linux3` 47374768044, the 99 cases of `v20-s1.json` 47374773317 against
the same file at `main` (`90c33dd`, read-back v20) 47374778971, started
within seconds of each other. Probes: run 47374757519 on
`probe/readback-v21` at `e4047c7` (`c5ba594` plus the probe workflow;
each job logs the commit it built). Note (2026-12-05): no copy of that
probe workflow is kept in this record; it ran the failed-setup report's
script (`../20261203-failed-setup-report/probe_failed.py`) with that
record's workflow minus its F5 job, at the commit above.

| Row | Result |
| - | - |
| A1 | **Holds.** 8 new tests in `test_v21.py` (16 there in all); the whole read-back suite, 126 tests, passes (12 skipped without `dtc`) [F]. |
| A2 | **Holds.** Scenario 1's six and scenario 2's three: 0 disagreements, no finding; `linux3`: 0 disagreements (with #249's amended N3-W1), the three controls without a finding; B1's b2 baseline: 25 of 25 exit 0, no finding, both B budgets active [F]. |
| A3 | **Holds**, the open part now observed. delay-2s-parked, fail3-budget and fail3-irq, 25 of 25 each: exactly CPU 3's assignment drift, "CPU 3 PPI 25 ... stale interrupt binding" and "CPU 3 PPI 27 ... stale interrupt binding"; no "CPU 3 PPI 26 ... missing" any more [F]. The maintenance PPI was left enabled on CPU 3 in all three, including when the replay was made to fail [F]. |
| A4 | **Holds.** No verdict of any method changes over the 99 cases (M6 48 pass, 45 finding, 6 error; M7 51, 42, 6 in both runs; the same three disagreements, v20's) [F]. Per-case findings from the job logs: in five cases (C2-R11, R13, R31, R32, R37) "CPU 0 PPI 26" and "CPU 2 PPI 26 ... missing interrupt binding" are gone and "CPU 0 PPI 25 ... stale interrupt binding" is new; in each, CPUs 0 and 2 have assignment drift; nothing else changed in any case [F]. One "CPU 2 PPI 27 ... missing interrupt binding" stays in those cases: it is the v19 rule on HAVEN's ownership table (the table holds no owner), not the GIC's enable bit, so it is a different check and is kept [F, `compare_ownership`]. |
| A5 | **Holds.** No change outside `tools/readback/` and this record [F]. |
| A6 | **Holds.** With `timeit` over 100000 calls on B1's four CPUs (Python 3.13, x86-64, this session's container): `compare_parked` 3.2 us a call, `drop_missing_on` 1.0 us [F]. M6's median over the 99 was 0.8 s in both runs this time (1.3 against 1.0 s in W6), which fits CI's run-to-run spread as the reason for W6 [I]. |

What v21a changes in practice: on a CPU that runs no partition, every
granted PPI is now judged once, by rule P: the clean state (all off) has
no finding from the GIC there, and anything left on, the maintenance
interrupt included, is named. Limits, as recorded above: P judges only
CPUs whose table entry is 0; it fires only where assignment drift fires;
its QEMU observations are under QEMU's built-in PSCI.
