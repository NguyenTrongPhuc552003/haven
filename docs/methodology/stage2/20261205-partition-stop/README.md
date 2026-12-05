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
