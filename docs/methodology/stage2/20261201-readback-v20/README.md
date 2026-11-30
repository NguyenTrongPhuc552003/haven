# Read-back v20: HCR_EL2's trap bits and the DMA VMID (design)

**Status:** design and expectations, 2026-12-01, before any code.
Owner-approved ("Approve", 2026-11-30, the proposal in
`../20261119-evaluation-campaign/c3/README.md`).

## Why

Three faults pass every method because read-back reads a value without
comparing it, or does not decode it [F]:

| Case | Fault | What read-back does today |
| - | - | - |
| blind H10 | `HCR_TSC` dropped from `HCR_HAVEN_DEFAULT`: a partition's SMC reaches the firmware, which can CPU_ON a CPU it was not given | M6 reads every CPU's HCR_EL2 but checks only VM (v15); M7 prints the interrupted CPU's HCR_EL2 and compares nothing |
| campaign W21 | the STE gets `vmid + 1` (0xC1) while HAVEN records and invalidates 0xC0 | the stream table is read; STE word 2 (S2VMID) is never decoded |
| blind H4 | the STE gets the owning partition's ID (1) as S2VMID, and HAVEN records the same | as W21 |

W21 and H4 need two different checks. In W21 the VMID is still unique,
but HAVEN's TLB invalidation for the stream (`smmu_invalidate_ste`,
`drivers/iommu/smmu_v3.c`) names 0xC0, so SMMU TLB entries tagged 0xC1
would survive a later change of the stream's STE [I]. In H4 the STE and
HAVEN's record agree, but the stream's TLB entries share a tag with
partition 1's CPU translations, which HAVEN keeps apart by design (DMA
VMIDs from `HV_SMMU_DMA_VMID_BASE`, 0xC0, one per window,
`src/core/dma/smmu.c`) [F].

## What HAVEN sets [F]

- HCR_EL2 is written in one place, `hv_arch_cpu_init` (`arch/arm64/cpu.c`),
  with `HCR_HAVEN_DEFAULT` = VM, RW, IMO, FMO, AMO, TSC, on every CPU
  HAVEN runs a partition on, A's and B's alike.
- Each DMA window gets its own stage-2 table and a VMID from 0xC0
  (`dma_vmid_take`); `smmu_v3.c` keeps the VMID of each stage-2 STE in
  `smmu.ste_vmid[sid]` and invalidates by it when the STE changes.
- CPU VMIDs are 8-bit (`VTCR_HAVEN_DEFAULT` sets no VS); the partition ID
  is the VMID (`hv_arch_stage2_enable(id, id)`).
- Scenario 1's grant (`../20261108-el3-readback/grant-demo-cpus.json`):
  stream 8 to partition 1; CPU 0 to partition 1, CPU 2 to partition 2.

## The rules [P]

**T, trap bits.** For every CPU granted to a partition and not waiting
for the guest (the CPUs v15 checks), HCR_EL2 must have IMO, FMO, AMO and
TSC set; VM stays v15's. Each clear bit is one finding, "CPU trap
drift", `CPU c: HCR_EL2.TSC clear`. The set is a fixed isolation policy
in read-back, taken neither from HAVEN's header nor from the grant:

| Bit | Without it (Arm ARM, HCR_EL2) |
| - | - |
| IMO | physical IRQs are taken at EL1: a partition takes interrupts HAVEN has not delivered to it |
| FMO | the same for FIQs |
| AMO | SErrors and asynchronous external aborts are taken at EL1, outside HAVEN |
| TSC | SMC from EL1 goes to EL3: PSCI CPU_ON, SYSTEM_OFF and the like without HAVEN's mediation |

Other bits HAVEN leaves clear are not demanded. Whether IMPLEMENTATION
DEFINED registers (HCR_EL2.TACR, TIDCP) let one core disturb another is a
board question [?], outside v20. Where the granted CPUs' HCR_EL2 values
differ from each other, the report notes it as an observation, not a
finding: HAVEN writes one value, and read-back does not assume it.

M6 reads every CPU's HCR_EL2 already. M7 has the interrupted CPU's (the
`RB S HCR_EL2` line; the CPU's MPIDR is in the `RB BEGIN` line) and
applies T to that CPU if it is granted.

**S1, the STE's VMID is the one HAVEN knows.** For every valid STE
whose configuration is stage 2 or stage 1+2, S2VMID (word 2, bits 15:0)
must equal `smmu.ste_vmid[sid]`, the VMID HAVEN invalidates by. Else
"DMA VMID drift", `SID s: S2VMID 0xc1, HAVEN invalidates 0xc0` (or
"HAVEN records none" when the entry is 0). Read-back finds `smmu` by
symbol and `ste_vmid` at a fixed offset that a `_Static_assert` in
`smmu_v3.c` pins, as `VGIC_ENABLED_OFFSET` is pinned in `vgic.c`. The
EL3 path dumps HAVEN's image, so M7 runs S1 too.

**S2, DMA VMIDs stay apart.** For the same STEs:

- S2VMID must not be the VMID of a CPU granted to a partition, read from
  that CPU's VTTBR_EL2 (bits 63:48; with 8-bit VMIDs bits 63:56 are
  RES0): "DMA VMID shared", `SID s: S2VMID 0x1 is CPU 0's VMID`.
- Two STEs with different S2TTB must not share an S2VMID: "DMA VMID
  shared", `SIDs s and t: S2VMID 0xc0 with two stage-2 tables`.

M6 has every CPU's VTTBR_EL2; M7 only the interrupted CPU's, so M7's S2
sees one CPU's VMID.

An image without the `smmu` symbol (an older build) skips S1 with an
observation. No grant change; the TF-A patch is unchanged.

## Expectations

| Row | Check | Expected |
| - | - | - |
| V1 | read-back unit tests | HAVEN's HCR_EL2 value: no finding; each of IMO, FMO, AMO, TSC cleared: one finding on that CPU; a CPU not granted, or waiting: none. S1: equal: none; unequal or 0: "DMA VMID drift". S2: a CPU's VMID: "DMA VMID shared"; two tables, one VMID: "DMA VMID shared"; one table, one VMID: none. No `smmu` symbol: an observation. All earlier tests pass |
| V2 | the controls: scenario 1 (six), scenario 2 (three), `linux3` (three), and B1's two-vCPU baseline (`../20261128-partition-b-vcpus/grant-b2.json`) | every method passes, M6 and (scenario 1) M7 included: no false finding from T, S1 or S2 |
| V3 | blind H10 at HEAD | M6: "CPU trap drift", HCR_EL2.TSC clear, on CPUs 0 and 2; M7: the same on the interrupted CPU |
| V4 | campaign W21 at HEAD | M6 and M7: "DMA VMID drift", SID 8, S2VMID 0xc1 against 0xc0 |
| V5 | blind H4 at HEAD | M6: "DMA VMID shared", SID 8, S2VMID 0x1 is CPU 0's VMID; M7: the same if the interrupted CPU is CPU 0 [?] |
| V6 | blind H8 | still missed: v20 reads no CNTHP_CVAL_EL2 |
| V7 | scenario 1 again with v20 (the cases whose patches apply at HEAD) | every M6 and M7 verdict that changes from v19 is listed and explained; the frozen campaign's and the blind run's figures stay as recorded, v20's beside them [?: no count predicted] |
| V8 | read-back's time | the M6 median rises by less than 0.5 s (one small array read; HCR_EL2 and VTTBR_EL2 are read already) |
| V9 | trusted code | +1 to +5 lines (the offset check in `smmu_v3.c`) |

A row that does not hold is recorded before anything changes.

## Out of v20

- H8 (the budget timer's run-time compare value) needs a read of
  CNTHP_CVAL_EL2 and a model of the budget; not proposed.
- Taking the expected HCR_EL2 from HAVEN's header would make read-back
  agree with HAVEN by construction; T stays a policy of its own.
