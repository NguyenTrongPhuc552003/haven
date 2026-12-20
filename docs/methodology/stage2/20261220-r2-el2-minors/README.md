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
