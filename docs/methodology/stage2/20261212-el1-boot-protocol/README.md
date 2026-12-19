# HAVEN meets Linux's EL1 boot requirements (design)

**Status:** design and expectations, 2026-12-12, before code.
Owner-approved 2026-12-12: "1. Approve 2. Approve 3. Approve ... it's up
to u as long as it's efficiently and stable" (the fix proposed in
`../20261212-cpu-max/`, SVE and SME against the same requirements, and
capturing the board's CPU features). Labels: **[F]** fact, **[S]**
source-derived, **[I]** inference, **[P]** proposal, **[?]** open.

## The problem

`../20261212-cpu-max/` showed that Linux in partition A stops on any CPU
with Pointer Authentication or FEAT_MOPS, because HAVEN does not set what
Linux's arm64 boot requirements ask of EL2 for a kernel entered at EL1,
and that an exception HAVEN does not handle loops silently [F]. The
board's Armv9 cores have Pointer Authentication [S], so this blocks G3.

## Source of truth

`Documentation/arch/arm64/booting.rst` (docs.kernel.org, read
2026-12-12), its requirements "if the kernel is entered at EL1 and EL2 is
present", per CPU feature [S]. Field positions are checked against
Linux's `arch/arm64/tools/sysreg` and the register encodings against
LLVM's assembler [F, both read on 2026-12-12].

## Design [P]

1. **One table, one place.** A portable function
   `hv_el1_boot_regs(ids, out)` (`src/core/boot_protocol.c`, host-tested)
   takes the ID register values and returns what EL2 must write, row by
   row from booting.rst:

   | Feature (ID field) | EL2 setting |
   | - | - |
   | Pointer Authentication (ISAR1 APA, API, GPA, GPI; ISAR2 APA3, GPA3) | HCR_EL2.API, APK = 1 |
   | FEAT_HCX (MMFR1.HCX) | HCRX_EL2 written (0 plus the rows below) |
   | FEAT_MOPS (ISAR2.MOPS) | HCRX_EL2.MSCEn, MCE2 = 1 |
   | FEAT_TCR2 (MMFR3.TCRX) | HCRX_EL2.TCR2En = 1 |
   | FEAT_FGT (MMFR0.FGT) | HFGRTR/HFGWTR/HFGITR/HDFGRTR/HDFGWTR_EL2 written: the n-bits of the features below set, every other bit 0 (no trap) |
   | SVE (PFR0.SVE) | CPTR_EL2.TZ = 0 (already); ZCR_EL2.LEN = 0xF on every CPU |
   | SME (PFR1.SME) | CPTR_EL2.TSM = 0 (already); SMCR_EL2.LEN = 0xF, FA64 if SMFR0.FA64, EZT0 if SME >= 2; HFGRTR/HFGWTR_EL2 nTPIDR2_EL0, nSMPRI_EL1 = 1 |
   | S1PIE (MMFR3.S1PIE) | HFGRTR/HFGWTR_EL2 nPIR_EL1, nPIRE0_EL1 = 1 |
   | Architected timer | CNTHCTL_EL2.EL1PCTEN = 1 |

   `arch/arm64/cpu.c` reads the ID registers on each CPU, calls it, and
   writes the registers; nothing else changes.
2. **An exception HAVEN does not handle stops the partition, loudly.**
   At the end of `hv_handle_sync`, with no handler installed, the CPU
   prints "HAVEN: unhandled exception from EL1 on CPU c: EC e, ESR s, ELR
   l; partition stopped", stops its partition's other CPUs and parks,
   as a stage-2 instruction abort does. A MOPS exception (EC 0x27, which
   booting.rst says the hypervisor must handle with MCE2 = 1) takes this
   path with its own name in the line: HAVEN pins each vCPU to one
   physical CPU, so the option change that raises one cannot occur [I];
   restarting the instruction is left until vCPUs can move.
3. **Not in this record** (limits): MTE2 (HCR_EL2.ATA needs tagged
   stage-2 memory), GCS, LS64, BRBE, PMUv3p9, SPE_FDS, FGT2 and GICv5 rows
   of booting.rst; none exists in QEMU 8.2.2's models used here [?, the
   board's cores to be checked when the board's CPU features are
   captured]. CPTR_EL2.ZEN/SMEN and SCTLR_EL2.EnTP2 belong to the
   E2H = 1 register formats; HAVEN runs with E2H = 0, where TZ and TSM
   are the controls [I].

## Expectations

| Row | Check | Expected |
| - | - | - |
| B1 | host tests | pass, with a test of `hv_el1_boot_regs` on three ID sets: no features (cortex-a72 like), Pointer Authentication with FGT and SVE (cortex-a710 like), all the rows (max like) |
| B2 | ARM64 build, both QEMU boots, the quality gate | pass |
| B3 | Linux on 2 vCPUs, free boot, 3 boots per setting: `cortex-a72`, `cortex-a57`, `cortex-a76`, `neoverse-n1`, `cortex-a710`, `neoverse-n2`, `max`, `max,sve=off,sme=off` | KDAL's demand in 3 of 3 each; no "unhandled exception" line; on `max`, no "trapped system register access" line for SMPRI_EL1 or TPIDR2_EL0 (ISS 0x380504/5, 0x3af501) |
| B4 | negative control: `max` on a scratch copy of the change with HCR_EL2.API and APK forced to 0 | 3 of 3: "unhandled exception from EL1 on CPU 0: EC 0x9" and partition A's CPUs `stopped` instead of a silent loop |
| B5 | campaign: scenario 1's controls and 99 cases, scenario 2's controls, `linux3` | no disagreements; any verdict change listed with its cause [P: none, all run on `cortex-a72`] |
| B6 | the Linux job, the R1 demo bundle run, the try bundle test | as before |
| B7 | trusted code | +60 to +140 code lines |

## Deviation and first results, before v2

1. **The first build did not link** (CI on #282 at `bfa567e`): the
   struct assignment that clears `hv_el1_boot` became a `memset` call,
   which HAVEN's freestanding link lacks; the host build hid it [F]. Fixed
   at `f23aa2c` by clearing field by field.

Probe run 48928983277 at `38b6340` (`f23aa2c` plus the probe workflow), 3
boots per setting [F]:

| Setting | Demand | "unhandled exception" | Summary line | SME traps |
| - | - | - | - | - |
| `cortex-a72`, `cortex-a57`, `cortex-a76`, `neoverse-n1`, `cortex-a710`, `neoverse-n2`, `max`, `max,sve=off,sme=off` | 3 of 3 each | none | "partition 1 stopped on CPUs 0 1; did not stop: none" | 0 |
| `max`, control (API and APK left 0) | 0 of 3 | "unhandled exception from EL1 on CPU 0: EC 0x9, ESR 0x26000000, ELR ...; partition stopped" in 3 of 3 | "partition 1 stopped on CPUs 0; did not stop: none" | 0 |

B3 and B4 hold at `f23aa2c`. The campaign at `f23aa2c` is running.

## Independent review (2026-12-12, at `f23aa2c`)

A read-only review agent: no blocker; every bit position, ID field and
encoding checked against booting.rst, Linux's `sysreg` and Arm's XML.

| # | Finding | Severity | Done in v2 |
| - | - | - | - |
| 1 | CNTVOFF_EL2 never written; booting.rst: "CNTVOFF must be programmed with a consistent value on all CPUs"; UNKNOWN at reset | should-fix | written 0 on every CPU |
| 2 | CNTHCTL_EL2 read-modify-written keeps UNKNOWN fields (ECV and others on Armv9.2) | should-fix | written whole: EL1PCTEN and EL1PCEN, the rest 0 (as Linux's own nVHE EL2 setup) |
| 3 | The stop on MOPS exceptions: a guest moving its own threads between its vCPUs (on a big.LITTLE SoC with different MOPS options) raises them, and Linux handles EL1 MOPS exceptions itself (`el1_mops`, `entry-common.c`) when MCE2 = 0 | should-fix | MCE2 left 0 so Linux handles them; MSCEn = 1. A deviation from booting.rst's MCE2 = 1, which asks the hypervisor to handle them; HAVEN never moves a vCPU, so it raises none of its own [I] |
| 4 | Field-by-field clearing misses fields added later | should-fix | a size assertion beside the field-by-field clearing, so a new field stops the build until it is cleared (changed from the shim first planned: a shim's own loop could be turned back into a `memset` call by GCC) |
| 5 | CPTR_EL2 bit 9 is RES1 (E2H = 0) but written 0; bit 12 (TSM) is RES1 when SME is absent | should-fix | RES1 includes bit 9; TSM = 1 when the CPU has no SME |
| 6 | FGT n-bits not set are RES0 without their feature; BRBE's rows (and BRBCR_EL2) and FGT2's registers are left out | note | recorded as limits |
| 7 | Hardening: SCTLR_EL2's EnIA, EnIB, EnDA, EnDB stay UNKNOWN; with API = 1 a guest can change the keys HAVEN's own signed returns would use, if the compiler emits PAC instructions | note | the four bits cleared; `-mbranch-protection=none` set for HAVEN's code |
| 8 | Print the cause before the stop lines; add FAR and the mode, since the exception can come from EL0 | note | done ("from a guest at EL0/EL1") |
| 9 | Code quality: compute HCR_EL2 once, named field constants, the PSCI stop path's own park loop, more tests (PAuth only through ISAR2, SME without FA64, S1PIE alone); MDCR_EL2 = 0 sets HPMN = 0, CONSTRAINED UNPREDICTABLE without FEAT_HPMN0 | note | HCR once; named fields; PSCI path uses `park_stopped`; the three tests; MDCR_EL2.HPMN = PMCR_EL0.N where PMUv3 exists |

| Row | Check | Expected (v2) |
| - | - | - |
| B1a | host tests | pass with the added cases |
| B2a | ARM64 build, boots, quality gate | pass |
| B3a | B3's eight settings at v2 | as B3 |
| B4a | the control at v2 | as B4, the line now naming FAR and the mode, printed before the summary line |
| B5a | campaign at v2 | as B5 |
| B7 | trusted code | over budget already (+140); recorded at v2 |

## v2 results so far, and one campaign change to explain (before its probe)

Probe run 48930165913 at `655f86b` (v2 `5520301` plus the probe workflow)
[F]: B3a holds (eight settings, 3 of 3 boots each reach the demand, no
"unhandled exception" line, no SME trap); B4a holds (the control: "unhandled
exception from a guest at EL1 on CPU 0: EC 0x9, ESR 0x26000000, ELR ...,
FAR ...; partition stopped" in 3 of 3, then "partition 1 stopped on CPUs
0"). After the runs the quality gate asked for unsigned shift counts
(`56cfb8b`, values and code unchanged).

Campaign at `5520301`: the controls of scenarios 1 and 2 give the
verdicts and findings of the stop-log runs case for case, with no
disagreements [F]. In `linux3`, N3-W1 (vCPU 2's virtual-timer route left
out) changed: M2 from finding (KDAL's demand, the hot-plug lines and the
stop line missing) to pass, and M5 from error to pass; M6 still reports
"CPU 3 PPI 27: missing interrupt binding"; no disagreement, since M2 and M5
are not in `n3.json`'s expectations for it [F]. In the three earlier runs
of this case (6cf7c93, d760376, 6479307) M2 was a finding and M5 an error
[F]. The design did not predict this.

| Row | Check | Expected |
| - | - | - |
| B5b | N3-W1 booted on Linux with 3 vCPUs, `probe_w1.py` (kept here), 2 boots each: `main`, v2, v2 without the CNTHCTL_EL2 write, v2 with MDCR_EL2 = 0 again | `main` stops before the demand, v2 reaches it [P, from the campaign]; which of the two timer and PMU changes makes the difference is not predicted [?] |

### B5b's probe did not reproduce the case (run 48933021571)

`main`, v2 and v2 without the CNTHCTL_EL2 write all reached the demand in
2 of 2 free boots of N3-W1 [F]; the MDCR variant did not build
(`mdcr_value` then unused, `-Werror`) [F]. The free boot does not run
KDAL's hot-plug test, which the campaign's `linux3` scenario runs and
whose lines are among N3-W1's missing ones [F], so B5b's probe was the
wrong harness: it shows only that N3-W1 does not stop a plain boot. The
probe script is kept with its fix for the MDCR variant.

| Row | Check | Expected |
| - | - | - |
| B5c | the campaign's own `linux3` run of N3-W1, three times (`n3w1x3.json`, kept here), on `main` and on v2, and on v2 without the CNTHCTL_EL2 write and with MDCR_EL2 = 0 | `main`: M2 finding and M5 error, as in the three earlier runs; v2: M2 and M5 pass; the two variants: not predicted [?] |

## Results at v2 (`e1db934`)

| Row | Result |
| - | - |
| B1a | holds: host tests pass on Ubuntu and Windows, `test_boot_protocol` included [F] |
| B2a | holds: ARM64 build and QEMU boots, partition B under TF-A, quality gate pass [F] |
| B3a | holds (probe run 48930165913, above) [F] |
| B4a | holds (same run, above) [F] |
| B5a | holds for the 99 cases (run 48930170569: 99 of 99 verdicts as the stop-log run, 0 disagreements; two cases' finding lines differ only in build-progress lines, since the build now has one source file more) and for both control sets [F]; `linux3`: N3-W1 as below |
| B5c | does not hold for v2 (runs 48934070028, 48934071959, 48934073622, 48934075589): `main`, v2 and both variants give M2 finding and M5 error in 3 of 3 each, 0 disagreements [F] |
| B6 | the Linux job passes [F]; the R1 demo bundle and the try bundle were not run here, since both workflows publish a package or a draft release; they run with R1's freeze check |
| B7 | over budget: +216 and −24 code lines in `arch/`, `src/`, `include/`, `cmake/` (comments and blank lines left out), against +60 to +140; the extra lines are the review's should-fixes (CNTVOFF, CNTHCTL, MDCR HPMN, SCTLR, the stop helpers) and the ID-register reads |

### N3-W1 follows timing, not v2

Counting every `linux3` run of N3-W1 so far: on builds without v2, M2 was
a finding and M5 an error in 6 of 6 runs (6cf7c93, d760376, 6479307, and
B5c's three on `main`); on v2, in 3 of 4 (B5c's three, plus the one pass
in run 48930168758) [F]. One of v2's own B5c runs printed "HOTPLUG-OFF
ok" before stopping, which none of `main`'s did [F]. The case leaves out
vCPU 2's virtual-timer route, so whether KDAL's hot-plug test gets through
depends on when that vCPU next needs its timer: the kind of race in
`20261205-w32-timer`, where rates moved with any code change [I]. One pass
in four is not a measured rate change, and the two variants carry no
information beyond that [I]. The pass in the full campaign is therefore not
evidence that v2 fixes or changes the case; no conclusion about CNTHCTL_EL2
or MDCR_EL2 is drawn. A 25-run comparison per build would settle a rate
change, if one ever matters for the thesis.

### What v2 does not cover

From the review: MTE2, GCS, LS64, BRBE (and BRBCR_EL2), PMUv3p9, SPE_FDS,
the FGT2 registers and GICv5 have booting.rst rows HAVEN neither sets nor
hides; QEMU's `max` boots Linux without them [F], a real core reporting
them may not. Firmware must set SCR_EL3.HXEn and FGTEn before HAVEN writes
HCRX_EL2 or the fine-grained trap registers [S, Arm ARM]. Which rows the
CIX P1's cores need is checked against the board's own ID registers when
it arrives (`G3` board readiness).

## Amendment 2026-12-19: SPE and TRBE (finding HC-10)

The review of 2026-12-13 asked whether booting.rst's SPE (and perhaps
TRBE) row is set. booting.rst has no row for base SPE or for TRBE; its
only SPE row is FEAT_SPE_FDS (HDFGRTR2/HDFGWTR2_EL2.nPMSDSFR_EL1), an
FGT2 register already listed above as a limit [S, kernel.org's booting.rst
of 2026-12-18]. What HAVEN does with them instead:

- `mdcr_value()` (`arch/arm64/cpu.c`) writes only HPMN, so MDCR_EL2.E2PB
  (bits 13:12) and E2TB (bits 25:24) are 0: the Statistical Profiling
  and Trace Buffer units stay owned by EL2, and EL1 accesses to their
  buffer registers trap to HAVEN, which reads them as zero [S, Arm ARM
  MDCR_EL2; F, read]. A partition cannot use SPE or TRBE.
- The CIX P1's cores have them (Cortex-A720 TRM: SPE configurable, TRBE
  implemented) [S], but the v7.3 board device tree has no SPE or TRBE node
  (`data/common/linux-dts-cix`, only the two core PMUs) [S], so Linux in
  partition A does not probe their drivers [I].

So this is a limit, now listed: profiling and trace buffers for partitions
need E2PB and E2TB handed to EL1 with their own isolation review (a buffer
written through the partition's stage 2), which is not planned for R1.
