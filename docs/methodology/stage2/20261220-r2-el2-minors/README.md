# Review R2's EL2 minors: trap log per register, state-changing PSCI calls always printed, GBPA on every SMMU failure (design and expectations)

Findings R2-H2, R2-H5 and R2-H6 of the independent review of
2026-12-20. **[F]** observed, **[S]** source, **[I]** inference, **[P]**
prediction.

## The problems [F, read]

- **R2-H2.** With HCR_EL2.TIDCP (record `20261219-impdef-trap`) every EL1
  access to an op0 = 3, CRn 11 or 15 encoding reads as zero or is ignored.
  `src/core/exc/sysreg_trap.c` logs only the first four trapped accesses
  of the whole system (one counter, not locked). Four accesses to one
  register hide every later register, so a result like "no trapped line
  for X" holds only if fewer than four traps came first. Observed at
  `main` (`68c7a42`) with `probes/impdef-many.S`: six reads of L2CTLR_EL1,
  then four other registers read and one written; HAVEN printed four lines,
  all ISS 0x346c21 (L2CTLR_EL1), and nothing about the other five
  accesses [F].
- **R2-H5.** The PSCI print budget (record `20261219-psci-print-budget`)
  prints the first 64 calls per CPU in full and always prints SYSTEM_OFF
  and SYSTEM_RESET; CPU_ON and CPU_OFF after the 64th call are counted,
  not printed. Observed at `main` with `probes/psci-late.S` (100
  PSCI_VERSION calls, then CPU_ON for a vCPU that does not exist, then
  CPU_OFF from vCPU 0, then SYSTEM_OFF): 64 PSCI_VERSION lines, then only
  SYSTEM_OFF [F]. Hot-plug evidence late in a run is lost.
- **R2-H6.** `smmu_v3_init` returns HV_ENOTSUP for a command queue smaller
  than HAVEN needs before `smmu_disable` sets GBPA.ABORT, although record
  `20261219-smmu-gbpa-abort` lists that path as covered. HAVEN stops on that
  error, so no partition runs, but DMA that bypasses a disabled SMMU is
  not aborted on that path.

## The change [P]

- **R2-H2:** one line per distinct register and direction (the ISS
  without Rt), for up to 16 of them, under a lock; then one line saying
  that later new registers are not printed. A guest hammering one
  register prints one line.
- **R2-H5:** CPU_ON (32 and 64) and CPU_OFF always printed, like
  SYSTEM_OFF and SYSTEM_RESET.
- **R2-H6:** GBPA.ABORT set before the HV_ENOTSUP return.

## Expectations

`run_probe.py HAVEN_REPO OUT PROBE 3`, QEMU 8.2.2, qemu-psci profile, 2
vCPUs, cortex-a72.

| Row | Check | Expected |
| - | - | - |
| L1 | `impdef-many` at `main` | as observed: four lines, all ISS 0x346c21; 3 of 3 |
| L2 | `impdef-many` with the change | six lines, one each: 0x346c21, 0x307c45, 0x347c65, 0x366c81, 0x367ca5 (reads as zero), 0x366c80 (write ignored); 3 of 3 |
| P1 | `psci-late` at `main` | as observed: 64 PSCI_VERSION lines, then only SYSTEM_OFF; 3 of 3 |
| P2 | `psci-late` with the change | 64 PSCI_VERSION lines, then CPU_ON (x1=0x7), CPU_OFF and SYSTEM_OFF lines; 3 of 3 |
| G1 | R2-H6 | read only: QEMU's SMMU has a large enough command queue, so the path does not run [F, read] |
| G2 | the probes of `20261219-impdef-trap` (I2) and `20261219-psci-print-budget` (F2) with the change | I2 still four lines (four distinct register and direction pairs); F2 unchanged (its flood has no CPU_ON or CPU_OFF) |
| G3 | host tests, builds, quality gate, CI, campaign controls, `linux2`, `linux3` | pass; 0 verdict changes |

## Results (pull request #314)

| Row | Result |
| - | - |
| L1 | holds: at `main`, four lines, all ISS 0x346c21 [F, local, 1 run before the record] |
| L2 | holds: six lines, 0x346c21, 0x307c45, 0x347c65, 0x366c81, 0x367ca5 (reads as zero), 0x366c80 (write ignored), 3 of 3 [F, local] |
| P1 | holds: at `main`, 64 PSCI_VERSION lines, then only SYSTEM_OFF [F, local] |
| P2 | holds: 64 PSCI_VERSION lines, then CPU_ON (x1=0x7, -2), CPU_OFF (-3, denied) and SYSTEM_OFF, 3 of 3 [F, local] |
| G1 | as stated: read only [F, read] |
| G2 | holds: `20261219-impdef-trap`'s probe still prints four lines (I2); `20261219-psci-print-budget`'s flood still 65 full and 4 summary lines, 6178 bytes (F2) [F, local] |
| G3 | holds after one fix: the first CI run (50651245746) failed the quality gate on `hv_handle_sysreg_trap`'s complexity (17) and `smmu_v3_init`'s length (101); the log line and the command-queue check moved to their own functions. Campaigns at the first commit: controls 6 of 6, `linux2` 3 of 3, `linux3` 6 of 6, 0 verdict changes (runs 50651243336, 50651245367, 50651247590); the split is mechanical, and host tests and L2 were rerun on it. The split then made the gate see `IDR1_CMDQS_SHIFT`'s signed shift as new (now `21U`). On that commit (`69ed374`) "Partition B under TF-A" failed once on `max` with two vCPUs: partition A's "IRQ test done" line was interleaved with a HAVEN line on the shared UART, so the marker was MISSING while B passed every check; the rerun of the same commit passed (run 50652956965) and the pull request merged [F] |
