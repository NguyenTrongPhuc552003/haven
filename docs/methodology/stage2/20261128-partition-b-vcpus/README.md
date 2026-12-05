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

Code at `03dfb35` (#241, after the review below). Mac builds with
Homebrew's `aarch64-linux-gnu-gcc` 15.2.0; CI run 46265362067 at `03dfb35`
(GCC 13, every job passed) and the first CI run, 46263717264 at
`f06db69`. Raw outputs (read-back reports, UART logs, the Mac builds)
stay in the workspace's `.work/b1/`, not in this repository. **[F]** fact
from a build, a log or a read-back report; **[I]** inference; **[?]**
open.

| Row | Result |
| - | - |
| P1 | **Does not hold.** The default builds' `haven.bin` differs from `main`'s (`55e59ae`): text 45220 to 45248 bytes (+28) in qemu-direct and qemu-psci on the Mac [F]; sizes depend on the compiler (CI's GCC 13 gives other figures) and no CI step compares with `main`. Compiled in the default build too: the loop over B's CPUs, the index lookup, and the VMPIDR_EL2 write, so B's guest now reads MPIDR_EL1 = 0x80000000 on CPU 2 [F] where it read the reset value before, which on QEMU is the CPU's MPIDR [I]. Keeping the one-vCPU path byte-identical would need it apart under `#if`, more trusted lines for no change the checks can see [I], so the code stays. Partition B's check passes on the default qemu-psci build and the direct boot check on qemu-direct [F]. |
| P2 | **Holds.** HAVEN logs "CPU 2 ready" and "CPU 3 ready, partition B started (VMID=2)"; both records pass every check (stage 5, at least 8 timer interrupts, no other interrupt, B's read of A's IPA denied on its CPU) on cortex-a72 and max, on the Mac and in CI [F]. Throttles on CPUs 2 and 3 in run 46263717264: 723 and 724 (cortex-a72), 725 and 725 (max) [F]. The CI step reports throttles without judging them, so a later CI pass re-establishes the records, not the throttling [F]. |
| P3 | **Partly holds.** The Linux half is shown: CI step "Linux in partition A (2 vCPUs), partition B with 2 vCPUs" (`run_linux_b2.py`): Linux brought up 2 CPUs, KDAL printed its demand, A's vCPU 1 started on CPU 1, the partition stopped by PSCI OFF, both of B's CPUs started; no "not delivered", "EL2 FATAL" or "failed to come online" (7 markers) [F]. The other half, both B records PASS beside Linux, is not observed: this run reads the UART only [F]. P2 and P7 show the records without Linux, a different interrupt load [I]. |
| P4 | **Holds.** A 3 vCPUs with B 2 is refused by the `_Static_assert` "a CPU would run vCPUs of partitions A and B"; B 3 by the `#error` on the range; A 2 with B 2 builds [F]. The refusal is now a CI step ("Partition A 3 vCPUs with B 2 vCPUs is refused") [F]. |
| P5 | **Holds**, below. |
| P6 | **Holds.** The cix-p1 build with B 2 compiles in CI, so `memory.h`'s static checks hold: B's CPUs 8 and 9 come after A's at most 8 and below the 12 CPUs [F]. The layout tests (`test_partition_layout_cix`, `_cix8`) pass on all three hosts; they do not depend on B's vCPU count, which changes no memory region [F]. That 9 is an A720 is still to be read on the board. |
| P7 | **Holds.** Under TF-A (CI): both records pass on cortex-a72 and max; throttles on CPUs 2 and 3 in run 46263717264: 716 and 716, 722 and 722 [F]. The timer interrupts reached both vCPUs, so each CPU TF-A started has B's PPIs [I]. |
| P8 | **Holds.** `tools/scripts/tcb-loc.sh`: 7170 to 7218 SLOC (+48) [F]. The script does not count `src/platform/*/memory.h`, which HAVEN compiles; B1's lines there are left out [F]. |

**P5.** Grant `grant-b2.json` (B on CPUs 2 and 3, PPI 27 on CPU 3 granted
to B). `readback.py BUILD grant-b2.json OUT --wait 20 --marker "IRQ test
done" --device virtio-rng-pci,disable-legacy=on,iommu_platform=on`, the
campaign's M6 flags, on cortex-a72 and max, on the Mac, at `acbef88` and
again at `03dfb35`; the same findings at both commits, but for one run
below [F]. Each fault is one
edit of `partition.c` in a scratch copy [F]:

| Run | Edit | Read-back (both CPU models, both commits) |
| - | - | - |
| baseline | none | matches the grant (exit 0) |
| F1 | `hv_arch_stage2_enable(index == 1 ? PARTITION_A_ID : PARTITION_B_ID, PARTITION_B_ID)`: vCPU 1 runs A's tables | one finding, `("CPU 3", "CPU stage-2 drift", "granted to partition 2, runs partition 1's stage-2 tables")` |
| F2 | B's loop of per-vCPU timer routes removed: no timer route for vCPU 1 | two findings, `("CPU 3 PPI 27", "missing interrupt binding", "granted but disabled")` and `("CPU 3 PPI 27", "missing interrupt binding", "HAVEN's ownership table holds no owner, granted partition 2")` |

(Findings as `readback.json` stores them, subject, class, detail.) Both
faults are found by existing rules (v15's CPU stage-2 check, v19's
binding check), with no new rule, as the design expected [F].

One F2 run on max at `03dfb35` also reported `("CPU 3 PPI 26", "missing
interrupt binding", "granted but disabled")`, HAVEN's budget timer: once
in ten F2 runs (once in five on max), never in ten baseline runs, over
both commits and both models [F]. Cause open [?]. One reading [I]: a B CPU reports ready before
it enables its PPIs and starts its budget, so a snapshot just after A's
marker can catch CPU 3 between the two; B1 starts CPU 3 after CPU 2, which
widens that window. Not shown.

Outside the rows: without any PCI device on the QEMU command line,
read-back reports A's PCI windows ("A PCI config", "A PCI BAR") as
missing bindings; with QEMU's default virtio devices (not behind the
SMMU) it reports two unenforced DMA masters [F, raw outputs in
`.work/b1/` only]. Both come from the run's setup, not B1 [I]; the grant
describes the campaign's setup, where the baseline matches.

## Limitations (B1)

- **A stop on one of B's vCPUs parks that CPU only** [F]. PSCI CPU_OFF,
  SYSTEM_OFF or SYSTEM_RESET from one B vCPU, or a stage-2 instruction
  abort, parks that CPU (`el2_exceptions.c`); `hv_partition_vcpus()` has
  no vCPU set for B, so the other vCPU runs on. B1 has no IPI to stop it.
  Partitioned real-time work on each core can live with this; a
  partition-wide stop for B goes with B2 (the parking lot).
  Lifted 2026-12-05 for SYSTEM_OFF, SYSTEM_RESET and the stage-2
  instruction abort (`../20261205-partition-stop/`): every CPU of the
  partition stops; CPU_OFF still stops one vCPU.
- **One B CPU can start without the other** [F]: if CPU 2 is not ready in
  time, HAVEN still starts CPU 3, and B runs with vCPU 1 only; the log
  says which CPUs started.
- **Guest B's cache maintenance on hardware** [I]: vCPU 1 runs
  `guest_mmu_enable` while vCPU 0 already runs with caches on; its
  `dc ivac` over the image covers vCPU 0's live record and state, and it
  writes the shared `l1[]` with its stage 1 off. QEMU models no caches, so
  nothing here shows it. On the board vCPU 0's data survives only if DC
  IVAC at EL1 is performed as clean and invalidate under HCR_EL2.VM, which
  is to be checked in the Arm ARM; else only vCPU 0 should invalidate. A
  cix-p1 board item.
  Desk check, 2026-12-05 (owner-approved: "Approve" to the Arm ARM check):
  - At EL1, with EL2 enabled and HCR_EL2.VM = 1, a DC IVAC performs a
    clean and invalidate, the same maintenance as DC CIVAC. Source: the
    Arm ARM text as quoted by an Arm engineer (Arm Community forum, thread
    46771, "A72 Invalidate dirty cache line (DC IVAC)"); Arm's shared
    pseudocode `AArch32_DC` turns an invalidate at EL1 into a clean and
    invalidate when `HCR_EL2.[DC,VM] != '00'`; gem5 implements the same
    rule for AArch64 (commit `c364f58`). The section in DDI 0487 is
    D7.5.9, "A64 Cache maintenance instructions"; its text could not be
    read from here, so the quote is secondary [source-derived].
  - HAVEN sets HCR_EL2.VM for every partition (`HCR_HAVEN_DEFAULT`,
    `arch/arm64/include/asm/sysregs.h`) [F]. So vCPU 1's `dc ivac` cleans
    vCPU 0's dirty lines before it invalidates them: vCPU 0's record and
    state survive on any core that follows the Arm ARM, which the CIX P1's
    Armv9.2 cores are specified to do [I].
  - The `l1[]` writes with stage 1 off go out as Device accesses while
    vCPU 0 may hold the same lines cacheable (mismatched attributes). Both
    vCPUs write the same three entries with the same values, so whichever
    copy wins, the table is the same [I]. No change to guest B; the board
    run at G3 still has to show it (a G3 row).
- **Campaign patches** [F]: B1 rewrote the code four case patches change
  or need as context, so they no longer apply at HEAD: `c2r/R14`,
  `c2r/R36`, `c2r/R42`, `hist/H4` (B's park condition and start block).
  With `c2r/R38` and `hist/H3`, which already did not apply on `main`, 6
  of 101. A rerun at HEAD leaves them out, as v19 did with its three
  (`../20261128-readback-v19/`); their frozen verdicts stand.
  Correction (2026-12-01, the haven triage): R42 does apply.
  `run_case.py` falls back to `patch -p1` when `git apply` refuses, and
  `patch` applies R42 with fuzz 1 at the right line; so 3 of the 4 do
  not apply, 5 of 101 with R38 and H3.
- Log lines still name CPU 2 for B's PPI and SPI ("PPI 27 on CPU 2",
  "-> CPU 2 (grant 2)"); they are about vCPU 0's routes, left as they
  are.

## Independent review (2026-11-29)

A read-only agent that had not seen the work checked the code and the
first version of this section (at `eba0494`) against the CI log and the
P5 reports. Every number and quoted text it could check matched, and it
found no defect in the per-vCPU index, stack or record logic. Its
findings and what was done:

1. P3 was judged against half its expectation: now "Partly holds".
2. A stop on one B vCPU parks that CPU only: a limitation above.
3. 8 more campaign patches no longer applied: the code now keeps
   `PART_B_CPU` (with `PART_B_CPU_N(i)` beside it), writes VMPIDR_EL2
   after the park, and leaves A's timer loop as before; 4 apply again,
   4 are listed above.
4. Guest cache maintenance on hardware: a limitation above.
5. P1 did not name the VMPIDR_EL2 write: named.
6. P5's finding text was a rendering: now as stored.
7. P1's sizes depend on the compiler: the compiler is named.
8. The CI step does not judge throttling, and P4 had no CI step: the
   first said in P2, the second added.
9. An out-of-range vCPU index shared vCPU 0's stack and record: guest B
   now parks that vCPU.
10. Hard-coded values: B's timer helper uses `PART_B_VTIMER_PPI`; a static
    check that `PART_B_ON_A` covers `PART_B_MAX_VCPUS`; a stale comment
    fixed; the log lines and the one-CPU start are noted above.
11. Record hygiene: where the raw outputs are, the PCI runs tagged, and
    what `tcb-loc.sh` leaves out.

It could not check the Mac-only figures (P1's sizes, P4's messages, P8's
totals), the P5 runs' commit and command (the reports record neither),
or the two PCI runs (no evidence file).
