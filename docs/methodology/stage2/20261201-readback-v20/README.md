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

Code at `f9a6f57` (branch `feat/readback-v20`). Campaign runs at
`ca00643`: 46476397037 (scenario 1's six controls), 46476403861
(scenario 2's three), 46476411211 (`linux3`, `n3.json`), 46476417331
(`v20-targets.json`: the baseline, W21 and the ten blind cases) and
46476424776 (`v20-s1.json`, scenario 1, 99 cases). The v19 baseline for
V7: 46476431482, the same 99 cases at `main` (`4cd7039` plus the cases
file only, branch `probe/v19-s1-99`). After the review below, `f9a6f57`
changed read-back's pointer handling only, and two runs were repeated
there: 46683326997 (the six controls) and 46683332242 (the targets),
with the same verdicts case for case. Verdicts and the evidence of
written and random cases are read from the runs' job logs; for held-out
cases (the C3B-H* cases are `"source": "heldout"`) the logs carry verdicts
only, so their evidence details come from the case files of the first
run, 46471276276 at `f926c72` (read on the Mac; same rules, before the
pointer change). **[F]** fact from a run, a test or the code; **[I]**
inference.

| Row | Result |
| - | - |
| V1 | **Holds.** 18 new tests (`test_v20.py`): HAVEN's value, each of the four bits cleared, H10's TSC on two CPUs, CPUs not granted or waiting, differing values as an observation, the EL3 CPU's registers; S1 equal, unequal (W21), none recorded; S2 a CPU's VMID (H4), two tables with one VMID, one table; abort, bypass and invalid entries ignored; no symbol; the array through the pointer; a pointer leading outside the image. All 110 read-back tests pass (12 skipped without `dtc`, as before) [F]. |
| V2 | **Holds for the twelve CI controls.** Scenario 1's six pass every method, M6 and M7 included (at `ca00643` and again at `f9a6f57`); scenario 2's three and `linux3`'s three pass [F]. Scenario 2 and `linux3` run on QEMU 8.2.2 with no SMMU stage 2, so HAVEN withholds the DMA grant there: those six exercise rule T only; S1 and S2 are exercised in scenario 1 [F]. `linux3`'s one disagreement, N3-W1 M1, was the same in v19's run 46130040417: a stale expectation in `n3.json` [F]. B1's two-vCPU baseline (`grant-b2.json`) is shown for M6 only, on the Mac, at `f926c72`, before the pointer change, and was not rerun [F]. |
| V3 | **Holds.** Blind H10: M6 and M7 "finding" (logs, `ca00643` and `f9a6f57`); the case file of 46471276276 names "CPU trap drift" on CPU 0 and CPU 2 for M6 (both models) and on CPU 0 for M7 [F]. |
| V4 | **Holds.** W21: M6 (both models) and M7 "SID 8: DMA VMID drift" [F]; the values (0xc1 against 0xc0) follow from the patch and the unit test's text [I]. |
| V5 | **Holds.** Blind H4: M6 and M7 "finding" (logs); "SID 8: DMA VMID shared" in the case file of 46471276276 [F]. The open part is answered by the TF-A patch: it arms the Secure timer in `bl31_plat_runtime_setup`, which TF-A runs once, on the cold-boot CPU, so M7 always reads CPU 0's registers [F, from the patch and TF-A's cold-boot path]. M7's rules T and S2 therefore never see a CPU of partition 2; that is a limit of M7, not of this case. |
| V6 | **Holds.** Blind H8 passes every method [F]. |
| V7 | **Holds.** Of 99 cases, 2 change verdict, both in M6 and M7 from pass to finding: C2-W21 ("DMA VMID drift", S1) and C2-V3-S9 ("DMA VMID shared", S2; v3's S9 first showed this blind spot) [F]. No verdict of M1 to M4 changes. Four cases that were findings already (C2-R11, R13, R31, R37) gain "CPU trap drift" on CPU 2 in M6, all four bits, M7 unchanged; they already had "CPU assignment drift" and "CPU stage-2 drift" there: CPU 2 never ran HAVEN's set-up, so its HCR_EL2 is the reset value [F, I for the cause]. One evidence change is not v20's: C2-W32's M6 lost "CPU 2 PPI 27: missing interrupt binding" on both models while M7 kept it, verdict unchanged; a timing difference like the PPI 26 window [I]. Tallies over the 99: M6 pass 50, finding 43, error 6 (v19) against 48, 45, 6 (v20); M7 53, 40, 6 against 51, 42, 6; the six errors are the same cases [F]. Left out of both runs: C2-R14, C2-R36, C2-R42 and C3-H4, as B1's record listed them; R42 does in fact apply (`run_case.py` falls back to `patch -p1`, which applies it with fuzz), so leaving it out was not needed, but it was left out of both sides [F]. The frozen campaign's figures stay as recorded. |
| V8 | **Holds.** M6 median 1.1 s (v19, 98 runs) against 1.2 s (v20, 98 runs) [F]. |
| V9 | **Holds in code lines, not in the script's count.** +2 code lines (the pointer in `smmu_v3.c`, its `extern` in `asm/smmu.h`); `tools/scripts/tcb-loc.sh` gives +7 (12087 to 12094), because without `cloc` it falls back to `wc -l` and counts the comments [F]. The expectation was written for the replaced offset check (below). |

**The blind cases under v20 [F].** Read-back (M6 and M7) finds 9 of the 10
(Clopper-Pearson 95 %: 55.5 % to 99.7 %), against 7 under v19; the miss
is H8. This is not a blind result: v20's rules were written for H4 and H10
after the cases were opened, so the two new detections are by
construction. The blind figure stays 7 of 10 (`c3/README.md`). The three
disagreements in 46476417331 and 46683332242 are the blind agent's M1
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
apply. What this changes:

- a new exported global in trusted code, which the approved design did
  not have (HAVEN never reads it; it adds no run-time behaviour) [F];
  the owner has not seen it before this record;
- S1 is skipped, with an observation in `readback.json`, for any image
  without `hv_smmu_ste_vmid`: every build before `ca00643`, where the
  design said "without the `smmu` symbol" [F];
- nothing pins the element type (16-bit) or the count (256,
  `SMMU_MAX_STREAMS`) any more: read-back assumes both; a HAVEN with more
  streams would give "HAVEN records none" for streams 256 and above [F];
- a pointer leading outside HAVEN's image skips S1 with an observation
  (`f9a6f57`, after the review) [F].

The runs above are at `ca00643` and `f9a6f57`; the first runs at
`f926c72` are superseded, except as the source of the held-out evidence
details and of B1's baseline (V2). That first v19 baseline (46471290387)
also lost 14 cases: `run_case.py` stops a shard at the first patch that
does not apply, so the baseline was rerun with the 99-case file.

**Limits.** M7 checks rules T and S2 on CPU 0 only (V5). HCR_EL2 bits
outside the four (TACR, TIDCP) are left as a board question. Two risks
for later campaigns [I]: a random mutation of `smmu_v3.c` can now hit the
pointer line, which read-back would report as DMA VMID drift; and M7's
dump is not atomic while `ste_write_s2` writes the STE before
`ste_vmid`, so a dump in the middle of an STE change could give a false
S1 finding (no STE changes after boot in scenario 1).

## Independent review (2026-12-01)

A read-only agent that had not seen the work checked the first version of
this section and the code against the runs' job logs (it re-parsed all
seven), the tests and the source. Every verdict, tally, median, test
count and line count matched. Its points, all applied above:

1. The held-out cases' logs carry verdicts only: their evidence details
   are now cited from the case files of the first run.
2. V5's "CPU 0" was argued from another case; the TF-A patch shows M7
   always reads CPU 0, a stated limit now.
3. "9 of 10" is not a blind rate: said so; the interval is labelled.
4. V2 now says which controls exercise S1 and S2, and that B1's baseline
   is M6 at `f926c72` only.
5. V9 holds in code lines, not in the script's count.
6. V7 now names the four cases left out, the M6-only gains, and C2-W32's
   evidence change.
7. The deviation now lists the exported global, the S1 skip, the unpinned
   type and count, and that the owner has not approved the global.
8. Code: the pointer's target is bounds-checked; the reason S1 is skipped
   is kept in `readback.json`; the `extern` moved out of the command-field
   block (`f9a6f57`).

## Expectations amended (2026-12-05)

`v20-s1.json` is the case file every scenario-1 run has used since v20; it
is not frozen (no `SHA256SUMS` lists it). Its expectations were copied
from `v19-s1.json`, so three of them predicted what read-back did before
v20, and every run since has reported the same three disagreements. They
change to what the runs have shown; the failed or superseded predictions
stay in the records that made them:

| Case | Method | Was | Now | Why |
| - | - | - | - | - |
| C2-W08 | M6 | finding | error | HAVEN halts before stage-2 setup, so there is no enforced state to read; recorded since the written cases' results (`../20261119-evaluation-campaign/c2/RESULTS-C2.md`, W08) and in C4-2 |
| C2-W21 | M6 | pass | finding | v20's rule S1 (an STE's S2VMID against HAVEN's) finds it, as this record's V4 predicted |
| C2-V3-S9 | M6 | pass | finding | v20's rule S2 (a DMA VMID shared) finds it, one of the two verdict changes of V7 |

Checked against the last two runs of the 99 cases (47374773317 at v21a,
47374778971 at `main`): 0 disagreements with the amended file in either
[F]. The frozen case files (`c2-written.json`, `c4-boot.json`) keep their
original predictions. From now on a disagreement in a scenario-1 run is a
change, not a known one.
