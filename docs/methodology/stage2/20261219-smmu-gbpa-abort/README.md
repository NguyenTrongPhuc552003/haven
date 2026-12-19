# DMA aborts while the SMMU is off: GBPA.ABORT (design and expectations)

Finding HC-08 of the independent review of 2026-12-13 (owner's records,
`STABILIZATION.md`). **[F]** observed, **[I]** inference, **[P]** proposal
or prediction.

## The problem [F]

`smmu_v3_init()` (`drivers/iommu/smmu_v3.c`) writes `SMMU_CR0 = 0` and
configures the stream table and queues before it enables the SMMU again.
While `SMMUEN = 0`, what an incoming transaction does is set by
`SMMU_GBPA`: with `ABORT = 0` (the reset value on QEMU 8.2.2, and what
firmware may leave) it bypasses translation and reaches any physical
address. HAVEN never writes `GBPA`. A device left doing DMA by firmware or
by a previous kernel can therefore write anywhere, HAVEN included, while
HAVEN sets the SMMU up, and for ever when the set-up fails before the
enable (`smmu_v3_init` returns `HV_EIO` or `HV_ENOTSUP`).

## The change [P]

Before `CR0 = 0`, `smmu_gbpa_abort()` waits for a pending GBPA update,
writes `ABORT` with `UPDATE` and waits until `UPDATE` reads 0 (SMMUv3
architecture, register `SMMU_GBPA`; Linux does the same in
`arm_smmu_update_gbpa()` before it disables an enabled SMMU). A timeout is
`HV_EIO`, like a missing `CR0ACK`. Nothing else changes: once `SMMUEN = 1`,
`GBPA` has no effect and the stream table decides, as before.

## Expectations

| Row | Check | Expected |
| - | - | - |
| G1 | read-back of the qemu-psci build on QEMU 8.2.2 (`readback.py`, its `GBPA=` line) | at `main`: `ABORT` (bit 20) clear; with the change: set; SMMU enabled in both |
| G2 | CI: every boot (qemu-direct, partition B, TF-A, Linux in partition A) | pass, unchanged |
| G3 | the 21 cases of `c4-boot.json` whose patch touches the SMMU code or grant, run at `main` and on this branch (`tools/campaign/cases/hc08-smmu.json`, a copy of those cases) | the same verdicts, except M6 of a case whose read-back reports the SMMU disabled: there DMA turns from "bypassed" to "denied" and M6 may turn from finding to pass. Any other difference is a disagreement |
| G4 | controls (`lr-controls-boot.json`) against the baseline | 0 verdict changes |

G3 prediction [P]: no case leaves the SMMU disabled, so 0 verdict
changes; if one does, it is a mutant that breaks the SMMU set-up, and the
change in its M6 is the point of this fix (the hardware would abort the
DMA), to be reported case by case.

## Results

To be written after the runs.
