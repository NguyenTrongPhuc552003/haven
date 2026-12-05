# A partition stops as a whole (design)

**Status:** design and expectations, 2026-12-05, before code.
Owner-approved 2026-12-05: "the remaining multi-vCPU limits" after the R1
demo path. Labels: **[F]** fact, **[I]** inference, **[P]** proposal,
**[?]** open.

## Why this limit first

The open multi-vCPU limits (records, `work/haven-multi-vcpu-limits.md`):
a stop on one vCPU, guest IROUTER writes, one emulated-GIC lock,
compile-time vCPU caps, and the board checks of G3. Ranked by what the
thesis claims and what the board will need:

| Limit | Effect | Rank |
| - | - | - |
| A stop on one vCPU parks that CPU only | a partition HAVEN reports as stopped keeps running on its other CPUs: a containment gap and a false log line | **first (this record)** |
| B's `dc ivac` on the board (B1 limitations) | may lose vCPU 0's data on hardware; QEMU cannot show it | G3 desk check in the Arm ARM, no code yet |
| IROUTER writes kept in the model only | Linux's affinity changes have no effect | parking lot: not needed for the read-back question |
| one lock for the emulated GIC | contention between a partition's vCPUs | measure before changing |
| compile-time caps, board checks | known, documented | stay until G3 |

## What the code does today [F, `main` at `1da8adf`]

- PSCI SYSTEM_OFF and SYSTEM_RESET (`el2_exceptions.c`,
  `hv_handle_psci_call`): the other vCPUs are stopped first only when
  `hv_partition_vcpus(cpu)` returns a vCPU table, which only partition A
  has; `hv_partition_stop_vcpus` asks each of A's vCPUs in state ON to
  stop (`hv_arch_stop_cpu`: a stop request and HAVEN's IPI, then a wait
  of up to 100 ms for `cpu_stopped`).
- A stage-2 instruction abort with the stop action (`HV_S2F_STOP`) parks
  the faulting CPU only, for A and for B, and prints "partition stopped
  after stage-2 instruction abort; CPU parked"; the comment says "Other
  CPUs and partitions are not affected".
- Partition B (B1, `HAVEN_PART_B_VCPUS` = 2): any stop parks that CPU
  only; the B1 record lists it as a limitation.
- A CPU waiting in `hv_arch_stop_cpu` runs with interrupts masked, so two
  CPUs of one partition stopping at the same time each wait the full
  100 ms for the other and print "did not stop" [I, from the code; not
  observed].

So for a partition with more than one CPU, "partition stopped" is true
only for A's SYSTEM_OFF/RESET; a stage-2 abort on any multi-CPU partition,
and every stop in B, leaves the partition running on its other CPUs.

## Design [P]

1. **One rule for which CPUs belong to the partition:** HAVEN's partition
   table (`cpu_partition[]`, already the control input of interrupt
   delivery). A new getter `hv_arch_cpu_partition(cpu)`. The partition on
   the stopping CPU is the one its table entry names.
2. **One stop function** in `partition.c`, `hv_partition_stop_others(cpu)`
   (replaces `hv_partition_stop_vcpus`): every other CPU whose table entry
   is the same partition gets `hv_arch_stop_cpu`, one deadline for all
   (100 ms, as now). Same for A and B; no vCPU table needed.
3. **Every stop path calls it:** SYSTEM_OFF, SYSTEM_RESET and the stage-2
   instruction abort stop. CPU_OFF stays one vCPU (PSCI's meaning).
4. **Two CPUs stopping at once:** before asking the others, the stopping
   CPU marks itself stopped (`cpu_stopped[self]`, the word
   `hv_arch_stop_cpu` already waits on), so a peer waiting on it returns
   at once. Each CPU then parks itself as now.
5. **Logs:** the stopped peers keep their line ("partition stopped by its
   vCPU on another CPU; CPU N parked"); the abort comment and the B1
   record's limitation are updated.

Not changed: the lifecycle state (each CPU still writes its own
`stopped`), read-back (v22 already judges `stopped` CPUs), CPU_OFF,
partition start-up (one B CPU can still start without the other).

## Expectations

Probes on CI, scratch copies of `main` with this change, partition B on two
vCPUs (CPUs 2 and 3), qemu-psci, `cortex-a72`, 25 runs each, read back
with v22 after the marker. Seeds in guest B after its stage 5 (about 4.5 s
after power-on): vCPU 1 calls SYSTEM_OFF (`off1`); vCPU 0 jumps to an
unmapped IPA (`abort0`); both vCPUs call SYSTEM_OFF at the same counter
value (`off-both`); and `off1` on `main` without the change (`off1-main`).

| Row | Check | Expected |
| - | - | - |
| P1 | build and tests | ARM64 builds; host tests pass; a host test covers "which CPUs to stop" from a table |
| P2 | `off1` | CPUs 2 and 3 `stopped`; CPU 2 logs "partition stopped by its vCPU on another CPU"; CPUs 0 and 1 (A) as in the baseline; no H, P or K finding for CPUs 2 and 3; 25 of 25 |
| P3 | `abort0` | as P2 with the roles swapped (CPU 2 the abort line, CPU 3 the peer line); 25 of 25 |
| P4 | `off-both` | both `stopped`, no "did not stop" line; 25 of 25 |
| P5 | `off1-main` | CPU 3 `stopped`, CPU 2 `running`: the limit as recorded today; 25 of 25 |
| P6 | A unchanged | the `linux-partition` job (N = 2 and 3) and partition A's SYSTEM_OFF in the existing probes: same results as before |
| P7 | campaign | scenario 1's 99 cases and the controls: no verdict changes [P]; any finding that changes is listed with its cause |
| P8 | trusted code | +10 to +40 code lines in `src/`, `arch/`, `include/` (a function replaced, one getter, two call sites) |

## Limits known now

- Partition A's stage-2 abort with two vCPUs is not seeded (A's test
  guest has one vCPU; Linux cannot be made to fault there simply); A
  takes the same path as B by construction (design item 2) [I].
- A CPU that is in a long EL2 handler with interrupts masked still delays
  the stop up to the deadline, as today.
- Restarting a partition (SYSTEM_RESET) is still not implemented.

## Deviations, recorded before the results

1. **The first build did not stop anything new.** Probe run 47476446432
   at `3ab8f15` (the first code commit plus the probe): `off1` left CPU 2
   `running` beside CPU 3 `stopped`, and `abort0` left CPU 3 `running`, in
   25 of 25 each, exactly as `off1-main` [F]. Cause: `hv_partition_stop_others`
   sat inside `partition.c`'s block for partition A's DTB
   (`#if defined(HAVEN_PART_A_DTB_IPA) && ...`), which these builds (A on
   one vCPU, no DTB) leave out; `el2_exceptions.c` referenced it as a weak
   symbol, so the link resolved it to NULL and the call was skipped
   without a word [F, from the source and the missing log lines]. Fix: the
   function moved to file scope under `HAVEN_ARCH_ARM64` only, and the
   reference is now strong, so an ARM64 build without it fails to link.
   The probes and the campaign run again at the fixed commit; the first
   run's rows are kept below as evidence of the bug, not as results.

## Independent review (2026-12-05, at `3a86aa3`)

A read-only review agent, given the diff, this record and the probe
results so far. No blocker. What was found and what is done:

| # | Finding | Severity | Done |
| - | - | - | - |
| 1 | A CPU still in set-up can miss the stop: CPU 2 runs B before CPU 3 is switched on; a stop on CPU 2 in that window leaves CPU 3 out of the table scan, and CPU 3 then runs B alone. The same window exists for A's CPU_ON. Not a regression, but it contradicts "stops as a whole" | should-fix | fixed in v2 (below): a per-partition "stopping" word, checked by a CPU in set-up after it publishes its table entry |
| 2a | The design named a getter `hv_arch_cpu_partition(cpu)`; the code exports the array, read with plain loads while other CPUs write it with plain stores (a C11 data race, benign for aligned words on arm64) | should-fix | fixed in v2: atomic store in the setter, atomic loads in the scan (deviation 2) |
| 2b | "One deadline for all": the code waits up to 100 ms per peer in turn, interrupts masked (up to 700 ms with 8 vCPUs) | should-fix | kept, recorded as deviation 3: changing `hv_arch_stop_cpu` would move campaign case R20's mutant off the code it mutates |
| 3 | P4 does not show the two stops overlapped; no negative control shows the self-mark is what prevents the mutual wait | should-fix | v2: P4 reports the overlapping runs; a control without the self-mark |
| 4 | The peer mask silently does nothing above 32 CPUs | note | v2: a static assertion beside the table |
| 5 | A peer in CPU_OFF: a false "did not stop" and a STOP request that can outlive `hv_arch_cpu_requests_reset` | note | limit below; it matters once SYSTEM_RESET restarts a partition |
| 6 | `hv_arch_mark_stopped()` takes the CPU from the hardware, `hv_partition_stop_others(cpu)` from its caller; `hv_arch_stop_cpu`'s comment | note | v2: the CPU is passed; comment updated |
| 7 | The table is the right source; a whole-partition stop is the right containment; the logs do not name the CPUs stopped; the abort path skips `hv_arch_irq_report` | note | limit below |
| 8 | The strong reference breaks no current build; campaign patch R20 still applies (fuzz 1) and now reaches B's stops: check its verdict in P7 | note | P7 |
| 9 | Count a probe row only if its expected stop line is in the UART (the read is at a time limit) | note | done in the results |
| 10 | `hv_partition_peers` in `psci.c`; two `extern` declarations of `hv_arch_stop_cpu` and a mid-file include in `partition.c`; no `n > 32` test | note | v2: one declaration, the include at the top, the test; the function stays in `psci.c` (host-tested with the PSCI stop rules) with a comment |

## v2 expectations (2026-12-05, before the v2 code)

| Row | Check | Expected |
| - | - | - |
| Q1 | build and tests | host tests pass with the `n > 32` case; ARM64 builds |
| Q2 | `abort0-early`: guest B's vCPU 0 jumps to IPA 0x40000000 in its first C call (`guest_b_stage(1)`, right after its MMU is on), before CPU 3 is necessarily up | CPUs 2 and 3 `stopped` in 25 of 25: CPU 3 either takes the stop request or sees the stopping word in set-up and parks with "partition stopping; CPU 3 parked in set-up"; B never runs on CPU 3 alone [P] |
| Q3 | `off1`, `abort0`, `off-both` at v2 | as P2 to P4 |
| Q4 | `off-both`: overlap | the runs where both CPUs print their own "partition stopped by PSCI OFF" are counted; in those, no "did not stop" line |
| Q5 | `off-both-nomark`: v2 without the self-mark | in runs where both CPUs reach their own stop, "CPU n did not stop within 100 ms" appears [P, if any run overlaps] |
| Q6 | campaign and the Linux job at v2 | as P6 and P7 |
| Q7 | trusted code | v2 adds +15 to +35 code lines over v1 |

## Deviations found in the v2 probe run (47478927549, at `f1b4768`), before v2a

2. **The set-up park stopped the budget, unlike every other stop path.**
   In `abort0-early`, CPU 3 parked in set-up in 7 of 25 runs, and in
   exactly those 7 read-back reported "CPU 3 PPI 26 ... missing interrupt
   binding" (exit 1) [F]. `part_stop_if_stopping` called
   `hv_arch_budget_stop`, which disables HAVEN's budget PPI; the other
   stop paths (PSCI, abort, stop request) leave it enabled, and read-back
   expects it on a granted CPU [F, C4 of `../20261205-cpu-state/`]. v2a
   drops the budget stop there, so a stopped CPU looks the same whichever
   path stopped it.
3. **`off-both-nomark` did not build:** the probe's edit text occurs twice
   in v2 (`hv_arch_mark_stopped(cpu);` before two loops); the edit now
   names the first loop.
4. **One deadline per peer, not one for all** (review 2b), kept: up to
   100 ms per peer in turn, so with 8 vCPUs up to 700 ms with interrupts
   masked.

| Row | Check | Expected (v2a) |
| - | - | - |
| Q2a | `abort0-early` at v2a | CPUs 2 and 3 `stopped` in 25 of 25 and no finding |
| Q3a to Q6a | as Q3 to Q6, at v2a | as there |
