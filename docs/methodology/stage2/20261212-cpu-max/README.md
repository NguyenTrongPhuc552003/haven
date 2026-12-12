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
