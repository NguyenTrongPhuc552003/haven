# Read-back v20: HCR_EL2's trap bits and the DMA VMID (design)

**Status:** design and expectations, 2026-12-01, before any code.
Results: 2026-12-01, below.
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

## Results (2026-12-01)

Code at `ca00643` (branch `feat/readback-v20`). Campaign runs at
`ca00643`: 46476397037 (scenario 1's six controls), 46476403861
(scenario 2's three), 46476411211 (`linux3`, `n3.json`), 46476417331
(`v20-targets.json`: the baseline, W21 and the ten blind cases) and
46476424776 (`v20-s1.json`, scenario 1, 99 cases). The v19 baseline for
V7: 46476431482, the same 99 cases at `main` (`4cd7039`, branch
`probe/v19-s1-99`, which adds only the cases file). Verdicts and
evidence are read from the runs' job logs. **[F]** fact from a run, a
test or the code; **[I]** inference.

| Row | Result |
| - | - |
| V1 | **Holds.** 17 new tests (`test_v20.py`): HAVEN's value, each of the four bits cleared, H10's TSC on two CPUs, CPUs not granted or waiting, differing values as an observation, the EL3 CPU's registers; S1 equal, unequal (W21), none recorded; S2 a CPU's VMID (H4), two tables with one VMID, one table; abort, bypass and invalid entries ignored; no symbol; reading the array through the pointer. All 109 read-back tests pass (12 skipped, as before) [F]. |
| V2 | **Holds.** Scenario 1's six controls pass every method, M6 and M7 included; scenario 2's three and `linux3`'s three pass [F]. `linux3`'s run reports one disagreement, N3-W1 M1 (host tests find it); v19's `linux3` run (46130040417) gave the same verdict, so the expectation in `n3.json` is stale, not changed by v20 [F]. B1's two-vCPU baseline (`grant-b2.json`) gave no finding on the Mac on `cortex-a72` and `max` at `f926c72`, before the change below; the change does not touch the rules [I]. |
| V3 | **Holds.** Blind H10: M6 "CPU trap drift" on CPU 0 and CPU 2 (both models); M7 on CPU 0 [F]. |
| V4 | **Holds.** W21: M6 (both models) and M7 "SID 8: DMA VMID drift" [F]; the values (0xc1 against 0xc0) follow from the patch and the unit test's text [I]. |
| V5 | **Holds.** Blind H4: M6 (both models) and M7 "SID 8: DMA VMID shared" [F]. The open part: M7 sees the CPU BL31 interrupted, here CPU 0 (H10's M7 finding names CPU 0 in the same run) [F]. |
| V6 | **Holds.** Blind H8 passes every method [F]. |
| V7 | **Holds.** Of 99 cases, 2 change verdict, both in M6 and M7 from pass to finding: C2-W21 ("DMA VMID drift", S1) and C2-V3-S9 ("DMA VMID shared", S2: v3's S9 was the case that first showed the DMA VMID blind spot) [F]. No verdict of M1 to M4 changes. Four cases that were findings already (C2-R11, R13, R31, R37) gain "CPU trap drift" on CPU 2, where they already had "CPU assignment drift" and "CPU stage-2 drift": CPU 2 never ran HAVEN's set-up, so its HCR_EL2 is the reset value [F, I for the cause]. M6 tally over the 99: pass 50, finding 43, error 6 (v19) against 48, 45, 6 (v20); M7: 53, 40, 6 against 51, 42, 6 [F]. The frozen campaign's figures stay as recorded. |
| V8 | **Holds.** M6 median 1.1 s (v19, 98 runs) against 1.2 s (v20, 98 runs) [F]. |
| V9 | **Holds.** Trusted code: +2 code lines (`const uint16_t *const hv_smmu_ste_vmid = smmu.ste_vmid;` in `smmu_v3.c`, its `extern` in `asm/smmu.h`), +7 physical lines with comments [F; `cloc` was not available where this was counted, `tcb-loc.sh` falls back to `wc -l`: 12087 to 12094]. |

**The blind cases under v20 [F].** Read-back (M6 and M7) now finds 9 of
the 10 (95 %: 55.5 % to 99.7 %), against 7 under v19; the miss is H8.
The three disagreements in 46476417331 are the blind agent's M1
expectations for H1, H3 and H5, as in the blind run.

**A deviation from the design [F].** The design pinned `ste_vmid`'s
offset with a `_Static_assert` in `smmu_v3.c`, as `vgic.c` pins
`VGIC_ENABLED_OFFSET`. The first scenario-1 run at `f926c72`
(46471282798) showed the cost: C2-R21, which doubles the SMMU command
queue, moved the array, so the assert stopped every build and every boot
method reported a build failure where v19 saw a pass. HAVEN now exports
a constant pointer to the array, `hv_smmu_ste_vmid`, which read-back
finds by symbol, whatever the layout (`ca00643`); the struct and its uses
are unchanged, so the case patches that touch them (R10, R45) still
apply. All runs above are at `ca00643`; the first runs at `f926c72` are
superseded. That first v19 baseline (46471290387) also lost 14 cases:
`run_case.py` stops a shard at the first patch that does not apply, so
the baseline was rerun with the 99-case file.

**Not shown here:** the M7 evidence for S2 when the interrupted CPU is
not partition 1's; and HCR_EL2 bits outside the four (TACR, TIDCP), left
as a board question.
