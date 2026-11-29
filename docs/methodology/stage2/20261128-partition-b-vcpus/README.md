# Partition B with more than one vCPU (design)

**Status:** design and expectations, 2026-11-28, before any code.
Results: 2026-11-29, below.
Owner-approved as the next step ("Approve", 2026-11-28).

## Question

The CIX P1 plan gives the real-time partition "2 to 4 cores of the other
A720 cluster" (`../../../architecture/cix-p1-partition-plan.md`). Partition B
has one vCPU today, started by HAVEN at boot on one CPU (`PART_B_CPU`), and
HAVEN's multi-vCPU code (the vCPU table, PSCI CPU_ON from the guest, the
peer set for SGIs) belongs to partition A only. What is the smallest
change that gives B several vCPUs whose isolation read-back can check?

## Options [P]

| Option | What B gets | Cost |
| - | - | - |
| B1 | HAVEN starts every vCPU of B at boot, one per CPU, each with its own stack slot and status record; the vCPUs share B's memory but send no interrupts to each other | a loop over B's CPUs where there is one CPU today; B's guest picks its slot from its MPIDR |
| B2 | B starts its vCPUs by PSCI CPU_ON, as A does | the vCPU table, request words and peer set per partition (lifts "one multi-vCPU partition at most"); more trusted code |
| B3 | an SMP RTOS in B (global scheduling, IPIs) | B2, plus SGIs between B's vCPUs |

**B1 now.** Partitioned scheduling (each core its own fixed task set, no
migration) is the usual way to run hard real-time work on several cores,
and it needs no IPIs [I]. B1 keeps B free of PSCI and SGI paths, so the
trusted code grows least. B2 and B3 go to the parking lot until a
workload needs global scheduling.

## Design B1 [P]

- **Platform:** `PART_B_VCPUS` (default 1) and `PART_B_CPU(i)`. qemu-virt:
  CPUs 2 and 3, so B with 2 vCPUs needs partition A on at most 2 (CPU 3 is
  A's vCPU 2 otherwise; a static check refuses the overlap). cix-p1:
  logical 8 and 9 (cores 0x800 and 0x900); that 9 is an A720 is to be read
  on the board, as for 8 (`../20261123-cix-p1-partition-b/`, P1).
- **HAVEN:** the CPU_ON and ready handshake for each B CPU in turn, as
  today for one; on each, B's stage-2 tables, `cpu_partition`, the timer
  PPI 27 routed to B, B's budget, and VMPIDR_EL2 = vCPU index, so the
  guest sees MPIDR 0, 1, ...
- **Guest B** (`tests/demos/guest_b_*`): the vCPU index from MPIDR_EL1.Aff0
  selects its stack and its status record (an array, one record per vCPU,
  same 19-word layout); vCPU 0 keeps the record's current place, so a
  one-vCPU build reads as before. `partition-b-check.py` reads N records.
- **Read-back:** no new rule; a grant with B on CPUs 2 and 3.

## Expectations

| Row | Check | Expected |
| - | - | - |
| P1 | default builds (`PART_B_VCPUS` 1) | `haven.bin` byte-identical to `main`'s; `guest_b.bin` may differ (the record array), and partition B's check passes as before |
| P2 | qemu-virt, A 1 vCPU, B 2 vCPUs | HAVEN logs both B CPUs ready; both records PASS (stage 5, at least 8 timer interrupts, no other interrupt); budget throttling on CPUs 2 and 3 |
| P3 | A 2 vCPUs (Linux) and B 2 vCPUs | Linux as in scenario 2; both B records PASS |
| P4 | A 3 vCPUs with B 2 vCPUs on qemu-virt | refused at compile time |
| P5 | read-back, grant with B on CPUs 2 and 3, P2's setup | matches the grant; two seeded faults on B's vCPU 1: A's stage-2 tables on CPU 3 (M6: CPU stage-2 drift), its timer route missing (M6, v19: missing interrupt binding) |
| P6 | cix-p1 builds with B 2 vCPUs | build, the static checks hold, the layout test passes |
| P7 | partition B under TF-A (CI) with B 2 vCPUs | passes (each started CPU replays its PPIs) |
| P8 | trusted code | +20 to +60 lines |

A row that does not hold is recorded before anything changes.

## Results (2026-11-29)

Code at `f06db69` (#241). Mac builds with the workspace's cross toolchain,
and CI run 46263717264 (every job passed). **[F]** fact from a build, a
log or a read-back report; **[I]** inference.

| Row | Result |
| - | - |
| P1 | **Does not hold.** The default builds' `haven.bin` differs from `main`'s (`55e59ae`): text 45220 to 45248 bytes (+28) in both qemu-direct and qemu-psci [F]. The loop over B's CPUs and the index lookup are compiled in the default build too [F]; keeping the one-vCPU path byte-identical would need it apart under `#if`, more trusted lines for no change in behaviour [I], so the code stays. Behaviour as before: partition B's check passes on the default qemu-psci build [F]. |
| P2 | **Holds.** HAVEN logs "CPU 2 ready" and "CPU 3 ready, partition B started (VMID=2)"; both records pass every check (stage 5, at least 8 timer interrupts, no other interrupt, B's read of A's IPA denied on its CPU) on cortex-a72 and max, on the Mac and in CI; throttles on CPUs 2 and 3: 723 and 724 (cortex-a72), 725 and 725 (max) in CI [F]. |
| P3 | **Holds, for what the run can see.** CI step "Linux in partition A (2 vCPUs), partition B with 2 vCPUs" (`run_linux_b2.py`): Linux brought up 2 CPUs, KDAL printed its demand, A's vCPU 1 started on CPU 1, the partition stopped by PSCI OFF, both of B's CPUs started; no undelivered interrupt, no EL2 fatal error (7 markers) [F]. B's status records are not read in this run (UART only), so "both B records PASS" is not shown here; P2 and P7 show it without Linux [F]. |
| P4 | **Holds.** A 3 vCPUs with B 2 is refused by the `_Static_assert` on `PART_B_ON_A`; B 3 by the `#error` on the range; A 2 with B 2 builds [F]. |
| P5 | **Holds**, below. |
| P6 | **Holds.** The cix-p1 build with B 2 compiles in CI, so `memory.h`'s static checks hold: B's CPUs 8 and 9 come after A's at most 8 and below the 12 CPUs [F]. The layout tests (`test_partition_layout_cix`, `_cix8`) pass on all three hosts; they do not depend on B's vCPU count, which changes no memory region [F]. That 9 is an A720 is still to be read on the board. |
| P7 | **Holds.** Under TF-A (CI): both records pass on cortex-a72 and max; throttles on CPUs 2 and 3: 716 and 716, 722 and 722 [F]. Each CPU TF-A started took B's PPIs (the timer interrupts arrived), so the per-CPU replay works for the second CPU [I]. |
| P8 | **Holds.** `tools/scripts/tcb-loc.sh`: 7170 to 7213 SLOC (+43) [F]. |

**P5.** Grant `grant-b2.json` (B on CPUs 2 and 3, PPI 27 on CPU 3 granted
to B). `readback.py BUILD grant-b2.json OUT --wait 20 --marker "IRQ test
done" --device virtio-rng-pci,disable-legacy=on,iommu_platform=on`, the
campaign's M6 flags, on cortex-a72 and max, on the Mac. Builds from
`acbef88`'s sources (`f06db69` changes only how the VMPIDR_EL2 value is
written, not the value); each fault is one edit of `partition.c` in a
scratch copy [F]:

| Run | Edit | Read-back (both CPU models) |
| - | - | - |
| baseline | none | matches the grant (exit 0) |
| F1 | `hv_arch_stage2_enable(index == 1 ? PARTITION_A_ID : PARTITION_B_ID, PARTITION_B_ID)`: vCPU 1 runs A's tables | one finding: "CPU 3: CPU stage-2 drift: granted to partition 2, runs partition 1's stage-2 tables" |
| F2 | the `vtimer_assign` loop for B removed: no timer route for vCPU 1 | two findings, both "CPU 3 PPI 27: missing interrupt binding": "granted but disabled" and "HAVEN's ownership table holds no owner, granted partition 2" |

Both faults are found by the rules that exist (v15's CPU stage-2 check,
v19's binding check), with no new rule, as the design expected [F]. Two
runs outside these rows, kept for what they show: without any PCI device
on the QEMU command line, read-back reports A's PCI windows ("A PCI
config", "A PCI BAR") as missing bindings; with QEMU's default virtio
devices (not behind the SMMU) it reports them as unenforced DMA masters.
Both are the run's setup, not B1 [I]; the grant describes the campaign's
setup, where the baseline matches.
