# A CPU whose set-up fails says so (design)

**Status:** design and expectations 2026-12-03, merged before the code
(`ba1eb9f`, PR #250); results and the independent review below.
Owner-approved as a next step of `../20261201-ready-after-setup/`
(review point 5; "Approve", 2026-12-03).

## Why

Since `../20261201-ready-after-setup/`, a secondary CPU whose interrupt
replay or budget start fails parks without reporting [F]. The primary
cannot tell that from a slow CPU: it waits the whole deadline (100 ms,
`PART_B_READY_US`, `PART_A_READY_US`) and logs "CPU n not ready within
100 ms" either way (R3 against R5 there) [F]. A failure that comes from a
static condition, every boot, then reads like a timing problem.

## What the code does today [F]

`arch/arm64/smp.c` at `e3687d7`: each secondary has a state word
(`hv_cpu_state`, written only by that CPU: OFF, ENTERED, READY) and an
answer word (`hv_cpu_go`, written only by the primary: WAIT, GO, ABORT).
`hv_arch_cpu_wait_ready` polls the state word until READY or the deadline,
then writes GO or ABORT and returns 1 or 0. `src/core/partition.c`: B's
`part_b_start_cpu` and A's `hv_partition_start_vcpu` log "ready" or "not
ready within" from that result; the secondaries' failure paths call
`secondary_park`.

## Change [P]

1. **A failed state.** A new state value, `HV_CPU_FAILED`, and a reason
   word per CPU (`hv_cpu_fail`, written only by that CPU before the state
   word): 1 interrupts (`hv_irq_cpu_online`), 2 budget
   (`hv_arch_budget_start`). `hv_arch_cpu_report_failed(cpu, reason)`
   writes both (reason first, state with release) and signals; the
   secondary then parks as today.
2. **The primary stops waiting.** `hv_arch_cpu_wait_ready` returns 1 for
   READY, 0 for the deadline, and -1 for FAILED, as soon as it sees it; it
   answers ABORT in both failure cases, as today. Both callers log, for
   -1: "HAVEN: CPU n failed its set-up (interrupts|budget) - partition B
   not started" (A: "- vCPU i not started").
3. Nothing else changes: a slow CPU is still "not ready within"; the
   deadlines stay; read-back is untouched. A failed A vCPU still cannot be
   restarted (its state stays FAILED, as it stayed READY), which
   `hv_arch_cpu_prepare_start` already refuses.

## Expectations

| Row | Check | Expected |
| - | - | - |
| F1 | the checks that exist: host tests, qemu-direct, partition B one and two vCPUs (QEMU's PSCI and TF-A), Linux in A on 2 and 3 vCPUs, the campaign's controls in scenarios 1 and 2 and `linux3` | all pass as before |
| F2 | B, CPU 3's budget start made to fail (the probe of R5) | in 25 of 25 runs: "CPU 3 failed its set-up (budget) - partition B not started", no "not ready within" line for CPU 3; read-back as R5 (CPU 3's assignment drift and PPI 26, nothing else) |
| F3 | B, CPU 3's interrupt replay made to fail | 25 of 25: "CPU 3 failed its set-up (interrupts) - partition B not started"; CPU 3's budget never started (period 0); read-back reports CPU 3's assignment drift (whether also its PPI 26: CPU 3 never enabled it, so yes [I]) |
| F4 | B, the 2 s delay before CPU 3's replay (R3b's probe) | 25 of 25 as R3b: "not ready within 100 ms", then CPU 3 parks; no "failed its set-up" line: a slow CPU is not a failed one |
| F5 | A, Linux on 2 vCPUs, vCPU 1's budget start made to fail (a probe build booted by `run_n.py`) | in 3 of 3 boots: HAVEN logs "CPU 1 failed its set-up (budget) - vCPU 1 not started" (CPU 1 being the physical CPU of A's vCPU 1 in that layout [?]); Linux reports its second CPU as failing to come online and goes on with one; no "not ready within" line |
| F6 | trusted code | +10 to +30 code lines |

F2 to F5 use probe builds (a forced failure or delay in a scratch copy),
never merged; F2 to F4 run 25 times each on `cortex-a72` in CI. F5 is the
first seeded fault on A's secondary path (the ready-after-setup review,
point 8). A row that does not hold is recorded before anything changes.

## Results (2026-12-03)

Code: `5505a35` and `1180981` (branch `feat/failed-setup-report`, PR
#251; the second commit only reorders `hv_arch_cpu_wait_ready`'s
parameters, after the quality gate's clang-tidy flagged the CPU index and
the timeout as swappable). Probes on branch `probe/failed-setup-report`
(not for merge; `probe_failed.py` is kept here): run 47131058929 at
`35ea96a` (code `5505a35`), run 47131685710 at `e166a0a` (code `1180981`)
for F2 to F4, and run 47132164488 for F5 (code `1180981`). Campaign
controls at `1180981`: 47132202369, 47132209338, 47132214675.

| Row | Result |
| - | - |
| F1 | **Holds.** PR #251's CI passes (every check at `f8a46c1`, which differs from `1180981` only in this record: host tests, qemu-direct, partition B under TF-A, Linux in A on 2 and 3 vCPUs, quality gate; at `1180981` itself one `summary` check failed, the `linux3` campaign's below); scenario 1's six and scenario 2's three controls: 0 disagreements; `linux3`: the three controls pass, and the one disagreement is the stale N3-W1 M1 expectation, amended separately in PR #249 [F]. |
| F2 | **Holds.** 25 of 25 at each code commit (`5505a35`, `1180981`): "CPU 3 failed its set-up (budget) - partition B not started", no "not ready within" line; read-back exactly CPU 3's assignment drift and PPI 26; CPU 3's period 0 [F]. |
| F3 | **Holds.** 25 of 25 at each code commit: "CPU 3 failed its set-up (interrupts) - partition B not started"; period 0; read-back CPU 3's assignment drift and its PPI 26, nothing else [F]. |
| F4 | **Holds.** 25 of 25 at each code commit: "not ready within 100 ms", then "PROBE: CPU 3 parked"; no "failed its set-up" line; CPU 3's period 620000 with `active` 0, as R3b [F]. |
| F5 | **Holds in its HAVEN part; one clause not observed.** 3 boots each of N = 2 and N = 3: "HAVEN: CPU 1 failed its set-up (budget) - vCPU 1 not started", no "not ready within" line; Linux goes on with one CPU (N = 2: "Brought up 1 node, 1 CPU") or two (N = 3: vCPU 2 starts on CPU 3) [F]. Linux's own message for CPU 1 fell outside the probe's filter, so "reports its second CPU as failing to come online" was not observed as worded [F]. From "Bringing up secondary CPUs" to "Brought up" took 8.9 to 10.3 ms of Linux time in each N = 2 boot [F], less than the 100 ms the primary waited before the change [I: the same seed was not booted on the base code]. The physical CPU of A's vCPU 1 is CPU 1, as the row guessed [F]. This is the first seeded fault on A's secondary path. |
| F6 | **Does not hold.** `src/` and `arch/`: +63 and -11 lines that are neither blank nor comment-only, +52 net, against +10 to +30 [F]. The prediction counted the state, the reason word and the two log lines; it missed that each caller now has three outcomes to log, the two helpers (`secondary_fail`, `fail_name`), and clang-format's reflow of the changed declarations [I]. |

The F5 probe first failed to build: seeding `index == 1 ||` into A's
budget check let GCC narrow `index` past it and prove, for N = 2, that the
entry arrays would be overrun (`-Werror=array-bounds`). The seed now reads
`index` through a volatile; this is a property of the probe, not of the
change [F].

## Independent review (2026-12-03)

A read-only agent that had not seen the work reviewed the change and this
record and recounted the rows. No blocker. The memory ordering (the
reason stored before the state word's release, read after its acquire),
the single writer of each word and the GO/ABORT handshake were found
sound, and no path runs a partition without its budget. Its points:

| # | Point | Done |
| - | - | - |
| 1 | a FAILED that lands just after the deadline is logged "not ready within" | recorded here as a limit |
| 3 | a guest's CPU_ON retry on a failed A vCPU made `hv_arch_cpu_prepare_start` wait the full deadline, logging "not off" | refused at once, logged "failed its set-up earlier" (`6bfb096`); not yet exercised by a row |
| 4 | the reason values are defined twice, and `fail_name` called any value but 1 "budget" | a static assert ties the two; unknown values say "unknown" |
| 5 | the early park (a CPU not in the partition's map) still sends no report | out of scope, recorded |
| 6, 7, 8, 10 | counts per code commit, not pooled; F5's times as measured and its comparison as [I]; F1's commit; the status line | done |
| 11 | the seeds fail at the call site, so the failure inside `hv_arch_budget_start` (period written, GIC refusing the PPI) is never run; everything ran on QEMU `cortex-a72`; no host test of the -1 return | threats to validity, stated here |
| 12 | with two B vCPUs, "partition B not started" overstates: B runs on the other CPU | inherited wording, kept for the logs' readers and checks; recorded |
