# Why Linux in partition A does not boot with `-cpu max` (diagnosis)

**Status:** design and expectations, 2026-12-12, before the probe.
Owner-approved 2026-12-12: "Approve" (find why Linux does not boot under
HAVEN with QEMU's `max` CPU model; stop at a diagnosis before any change).
Labels: **[F]** fact, **[S]** source-derived, **[I]** inference, **[P]**
proposal, **[?]** open.

## The question

In `../20261206-q2b-waits/` (deviation 1), Linux in partition A with
`-cpu max` reached neither KDAL's demand nor any HAVEN counter line in 50
of 50 boots, before and after the LR change, while `cortex-a72` and
`cortex-a57` boot [F]. HAVEN's own test guests run on `max` [F, C2-W32].
The board's cores (CIX P1: Armv9.2) have features `max` has and
`cortex-a72` lacks, so the cause matters for G3.

## What the code and the architecture say

- HAVEN's HCR_EL2 is `VM | RW | IMO | FMO | AMO | TSC` (`HCR_HAVEN_DEFAULT`,
  `arch/arm64/include/asm/sysregs.h`); `API` (bit 41) and `APK` (bit 40)
  are 0 [F].
- With HCR_EL2.API = 0 and EL2 enabled, the Pointer Authentication
  instructions (PAC*, AUT*, RETAA/RETAB, BRAA-style branches, LDRAA/LDRAB)
  executed at EL1 trap to EL2 with EC 0x09; with APK = 0, EL1 accesses to
  the key registers (APIAKeyLo_EL1 and the others) trap with EC 0x18 [S,
  Arm's AArch64 system-register XML, HCR_EL2, A-profile 2026-03].
  `cortex-a72` has no Pointer Authentication, so nothing traps there;
  `max` has it [S, QEMU's `max` model].
- HAVEN's `hv_handle_sync` handles HVC, SMC, its system registers and
  stage-2 aborts from a lower EL; any other synchronous exception falls
  through to `global_handlers[HV_EXC_SYNC]`, which no partition setup
  installs, and returns with ELR unchanged [F, `el2_exceptions.c`]. The
  guest then executes the trapping instruction again: a silent loop.

**Hypothesis H [I]:** Linux enables Pointer Authentication for its own
code on `max`; its first key write (EC 0x18 on a key register, not one
HAVEN emulates) or PAC instruction (EC 0x09) traps to EL2, HAVEN neither
handles nor reports it, and that CPU loops on it for ever.

## Probe

A scratch build of today's `main` (Linux on 2 vCPUs, `run_n.py`'s free
boot) that prints, per CPU, the first three synchronous exceptions nothing
handles (EC, ESR, ELR). Two boots per CPU setting, on CI (Ubuntu's QEMU
8.2.2), `probe_max.py` and `probe-workflow.yml` kept here. Settings:
`cortex-a72` (control), `max`, `max,pauth=off`, `max,sve=off,sme=off`,
`max,pauth=off,sve=off,sme=off`, `cortex-a76`, `neoverse-n1`,
`cortex-a710`, `neoverse-n2` (a model QEMU 8.2.2 lacks is recorded as
such).

## Expectations

| Row | Check | Expected |
| - | - | - |
| X1 | `max`: the unhandled exception | probe lines with EC 0x18 (a key register) or 0x09 (a PAC instruction) on CPU 0, at a repeating ELR; no demand [P, from H] |
| X2 | which settings boot | `cortex-a72`, `cortex-a76`, `neoverse-n1` and `max,pauth=off` reach the demand with no probe line; `max`, `max,sve=off,sme=off`, and the models with Pointer Authentication (`cortex-a710`, `neoverse-n2`) do not [P, from H] |
| X3 | cost | nothing merges but this record; no HAVEN change in this record [F] |

If X1 shows another EC, H is wrong and the record says what the probe
shows instead.

## Limits known now

- QEMU 8.2.2 only; the board's cores may expose more features than any
  model here.
- The probe prints only exceptions that reach the end of
  `hv_handle_sync`; a loop elsewhere (for example in an emulated register
  read) would show no probe line.

## First results, and a second question (2026-12-12, before the second probe)

Run 48921976085 at `a38c611` (`main` plus the probe workflow), Ubuntu's
QEMU 8.2.2; the `neoverse-n2` job failed before the probe (the runner's
apt could not reach a package mirror, 403) and is re-run.

| Setting | Demand | Probe lines |
| - | - | - |
| `cortex-a72`, `cortex-a76`, `neoverse-n1` | 2 of 2 each | none |
| `max`, `max,sve=off,sme=off`, `cortex-a710` | 0 of 2 each | CPU 0, EC 0x09, ESR 0x26000000, the same ELR three times, after Linux's timer lines |
| `max,pauth=off`, `max,pauth=off,sve=off,sme=off` | 0 of 2 each | none |

- **X1 holds** [F]: the first unhandled exception is a trapped Pointer
  Authentication instruction (EC 0x09), on CPU 0, repeating at one ELR, on
  every setting that has Pointer Authentication (`max` with or without
  SVE and SME, and `cortex-a710`). H's first half is confirmed.
- **X2 holds only in part** [F]: `cortex-a72`, `cortex-a76`, `neoverse-n1`
  boot, and every setting with Pointer Authentication hangs, as
  predicted; but `max,pauth=off` does not boot either. With Pointer
  Authentication off, Linux gets further: its last line is
  "alternatives: applying system-wide alternatives", with and without SVE
  and SME, and no unhandled exception reaches the probe.

So there is a second blocker after the Pointer Authentication one, which
the probe cannot see [F]. Where each vCPU is when the boot stops is the
next question.

| Row | Check | Expected |
| - | - | - |
| Z1 | `max,pauth=off` and `max,pauth=off,sve=off,sme=off`, two boots each, QEMU's monitor `info registers -a` at 30 s and 32 s | each CPU's PC and exception level recorded; not predicted [?] |
| Z2 | reading Z1 | a CPU at EL2 whose PC stays in one HAVEN function means a loop in HAVEN; CPUs at EL1 with changing PCs and the UART stopped mean Linux waits for something (an interrupt or another CPU) [I, how the rows are read] |
| Z3 | `neoverse-n2` (re-run) | as X2: no demand, EC 0x09 [P] |

`probe_max2.py` and `probe-workflow-2.yml` are kept here.

## Second results, and the boot protocol (2026-12-12, before the third probe)

Run 48923006875 at `5c25fe4` (Z1, Z2), and the re-run `neoverse-n2` job of
48921976085 (Z3).

- **Z1** [F]: in all four boots, CPU 0 sat at EL1 at one PC in both dumps
  (offset 0x1e1a88 from a 2 MB boundary in every boot, so the same kernel
  code under KASLR), CPU 1 at EL1 at another fixed PC (offset 0x1d7534) or
  at HAVEN's EL2 code (0x80002bc4), CPU 2 (partition B) alternating between
  its idle loop (0x60000060) and EL2, CPU 3 off.
- **Z2** [I]: no CPU loops in HAVEN; partition A's two vCPUs are stuck in
  Linux, at EL1, each on one instruction, right after "applying
  system-wide alternatives".
- **Z3** holds [F]: `neoverse-n2` as `cortex-a710`: EC 0x09 on CPU 0, no
  demand.

**The boot protocol explains both blockers [S].** Linux's arm64 boot
requirements (`Documentation/arch/arm64/booting.rst`, read at
docs.kernel.org on 2026-12-12) say, for a kernel entered at EL1 with EL2
present:

- with Pointer Authentication: "HCR_EL2.APK (bit 40) must be initialised
  to 0b1" and "HCR_EL2.API (bit 41) must be initialised to 0b1"; HAVEN
  leaves both 0 (the first blocker, X1);
- with FEAT_MOPS: "HCRX_EL2.MSCEn (bit 11) must be initialised to 0b1",
  and HCRX_EL2.MCE2 (bit 10) to 1 with the hypervisor handling MOPS
  exceptions; HAVEN never writes HCRX_EL2. Linux printed "detected:
  Memory Copy and Memory Set instructions" in every hanging `pauth=off`
  boot, and its memory copy routines switch to those instructions when
  the alternatives are applied, the point where the boot stops [F, the
  logs]. With MSCEn = 0 they are UNDEFINED at EL1 [S], which fits two
  vCPUs stuck at EL1 with no exception reaching EL2 [I];
- with SME: CPTR_EL2.SMEN, SCTLR_EL2.EnTP2, SMCR_EL2.LEN and the
  fine-grained traps HFGRTR_EL2.nSMPRI_EL1 and nTPIDR2_EL0 must be set;
  the SME boots trapped exactly SMPRI_EL1 (ISS 0x380504/5) and
  TPIDR2_EL0 (ISS 0x3af501) [F, the UART].

The third probe tests the first two with scratch changes (never merged):
`pac` sets HCR_EL2.API and APK; `mops` writes HCRX_EL2.MSCEn and MCE2 on
every CPU where ID_AA64MMFR1_EL1.HCX says HCRX_EL2 exists.

| Row | Setting and change | Expected |
| - | - | - |
| W1 | `max,pauth=off,sve=off,sme=off` with `mops`; `max,sve=off,sme=off` with both | Linux reaches KDAL's demand in 2 of 2 each [P] |
| W2 | `max,sve=off,sme=off` with `pac` only; `cortex-a710` with `pac` | the first stops after "applying system-wide alternatives" with no probe line (the MOPS blocker left); `cortex-a710` (no FEAT_MOPS) reaches the demand [P] |
| W3 | `cortex-a72` with both (control); `max` with both | `cortex-a72` boots as before; `max` with SVE and SME on: not predicted [?], SME's own requirements are not met |

`probe_max3.py` and `probe-workflow-3.yml` are kept here.
