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
