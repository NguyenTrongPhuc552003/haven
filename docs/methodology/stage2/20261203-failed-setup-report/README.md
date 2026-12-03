# A CPU whose set-up fails says so (design)

**Status:** design and expectations, 2026-12-03, before any code.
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
