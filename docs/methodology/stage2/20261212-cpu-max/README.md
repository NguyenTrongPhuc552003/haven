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

Run 48923006875 at `56d65c6` (Z1, Z2), and the re-run `neoverse-n2` job of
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

## Third results and the diagnosis (2026-12-12)

Run 48924959428 at `782c61b` (`main` plus the probe workflow); the
`cortex-a72` job first failed before the probe (the runner's apt, as in
Z3) and passed on its re-run.

| Setting | Change | Demand |
| - | - | - |
| `cortex-a72` | pac and mops | 2 of 2 |
| `max,pauth=off,sve=off,sme=off` | mops | 2 of 2 |
| `max,sve=off,sme=off` | pac and mops | 2 of 2 |
| `max,sve=off,sme=off` | pac only | 0 of 2, last line "applying system-wide alternatives", no probe line |
| `cortex-a710` | pac | 2 of 2 |
| `max` (SVE and SME on) | pac and mops | 2 of 2 |

- **W1 holds** [F]: with MSCEn and MCE2 set, `max` without Pointer
  Authentication boots; with both changes, `max` without SVE and SME
  boots.
- **W2 holds** [F]: Pointer Authentication alone leaves the boot stopped
  where the MOPS blocker stops it; `cortex-a710`, which has Pointer
  Authentication and no FEAT_MOPS, boots with `pac` alone.
- **W3** [F]: `cortex-a72` boots with both changes (HCRX_EL2 is not
  written there, its ID field is 0). `max` with SVE and SME on also boots
  with both changes, although SME's own requirements are not met: HAVEN
  answered the trapped SMPRI_EL1 and TPIDR2_EL0 accesses with "reads as
  zero" and "write ignored" [F, the UART in Z1's runs], which is enough
  for this boot, not a claim that SME works [I].

### Diagnosis

1. **HAVEN does not meet Linux's arm64 boot requirements for a kernel
   entered at EL1** on CPUs with Pointer Authentication (HCR_EL2.API and
   APK must be 1) or FEAT_MOPS (HCRX_EL2.MSCEn, and MCE2 with MOPS
   exceptions handled) [S, booting.rst; F, HAVEN's HCR_EL2 and the absent
   HCRX_EL2 write]. Each is enough to stop Linux's boot, and setting the
   bits removes each stop (W1, W2) [F].
2. **An exception HAVEN does not handle loops silently.** A synchronous
   exception from a lower EL that `hv_handle_sync` does not handle returns
   with ELR unchanged, so the guest retries it for ever and nothing is
   logged [F, the code; X1's three identical ELRs]. Any future unhandled
   trap will look like this: a guest that stops without a word.
3. **For the board [I]:** FEAT_PAuth is part of every Armv9 core
   (mandatory from Armv8.3 [S]), so Linux in partition A on the CIX P1
   would stop at its first PAC instruction exactly as on `cortex-a710`,
   unless HAVEN sets API and APK. Whether the CIX P1's cores have FEAT_MOPS
   is not in the workspace's `data/` (no CPU feature listing there) [?].
   This is a G3 blocker found on QEMU.
4. The fixes are not made here (owner's condition: diagnosis first). A
   proposal for the next record [P]: set HCR_EL2.API and APK (each CPU
   runs one partition, so no key switching is needed today); write
   HCRX_EL2.MSCEn and MCE2 where FEAT_HCX exists and handle EC 0x27 (MOPS)
   exceptions by retrying them as the boot protocol's hypervisor section
   asks; report an unhandled lower-EL exception (inject an UNDEFINED into
   the guest or stop the partition with a line) instead of looping; meet
   SVE and SME's requirements or hide them from guests.

The probe branches `probe/cpu-max`, `probe/cpu-max-2` and `probe/cpu-max-3`
are not merged.
