# booting.rst's MTE row: HCR_EL2.ATA where the CPU has FEAT_MTE2 (design and expectations)

Finding XC-16 of the independent review of 2026-12-13 (owner's records,
`STABILIZATION.md`): "SDK kernel may enable features HAVEN does not set up
(MTE, GCS)". **[F]** observed, **[S]** source (document, binary or tree
named), **[I]** inference, **[P]** proposal or prediction, **[?]** open.

## The problem

1. **Linux asks for it.** booting.rst: "For CPUs with the Memory Tagging
   Extension feature (FEAT_MTE2): ... If the kernel is entered at EL1 and
   EL2 is present: HCR_EL2.ATA (bit 56) must be initialised to 0b1" (Linux
   6.6 and the current kernel.org text alike) [S]. HAVEN's boot protocol
   (`src/core/boot_protocol.c`, record `20261212-el1-boot-protocol`) left
   this row out as a limit, with GCS [S].
2. **The SDK kernel has MTE.** The SDK kernel is arm64 `defconfig` plus
   `CONFIG_KUNIT` (ELMOS `sdk/kernel.cfg`); `ARM64_MTE` is `default y` in
   `arch/arm64/Kconfig` [S]. So on a CPU with FEAT_MTE2 Linux enables MTE
   and offers `PROT_MTE` to user space [I].
3. **With ATA = 0, MTE does not work and nothing says so.** EL1 accesses
   to GCR_EL1, RGSR_EL1, TFSR_EL1 and TFSRE0_EL1 trap to EL2 [S, Arm ARM,
   HCR_EL2.ATA], where HAVEN reads them as zero and ignores writes, logging
   only the first four accesses (`src/core/exc/sysreg_trap.c`) [S, read];
   and Allocation Tag access is disabled at EL1 and EL0 [S, Arm ARM]. Linux
   believes MTE is on; user space gets either no tag checking or false tag
   faults [I].
4. **The board.** The Cortex-A720 and Cortex-A520 TRMs (102530_0001_04 and
   102517_0001_04) say each core "always implements" MTE, with MTE3 marked
   configurable; whether the CIX P1 is built with FEAT_MTE2 (tag storage) is
   not in the sources [S, ?]. The Orange Pi vendor kernels turn MTE off
   (`orangepi-build` at `a95129b`,
   `external/config/kernel/linux-6.1-cix-p1-current.config` and
   `linux-6.6-cix-p1-next.config`: `# CONFIG_ARM64_MTE is not set`) [S]:
   that says how CIX's Linux is configured, not what the cores report.
   Neither TRM lists FEAT_GCS, an Armv9.4 feature; both cores implement
   Armv9.2-A [S]. GCS is therefore not expected on this board [I].

## The change [P]

One row in `hv_el1_boot_regs()`: when ID_AA64PFR1_EL1.MTE (bits [11:8])
is 2 or more (FEAT_MTE2), `hcr_set` gets HCR_EL2.ATA. Nothing else:

- partition RAM is mapped at stage 2 as Normal write-back
  (`S2_MEMATTR_NORMAL_WB`, `arch/arm64/mm.c`), the attribute under which
  tagged accesses keep their tags [I, row M2 tests it];
- tags belong to physical granules, and a partition reaches only the
  granules its stage-2 tables map, so it cannot read or set another
  partition's tags [I];
- HAVEN itself never uses tags (SCTLR_EL2.ATA and TCF stay 0) [F, read].

**Not in this record (limits).** GCS (no row: absent on both cores [I,
from 4]; a CPU reporting it would still need booting.rst's GCS rows);
where the SoC keeps its tag storage (a carve-out of DRAM on some SoCs must
not be mapped to a partition) [?, a board fact for gate G3]; and the
review's other unset rows (LS64, BRBE, PMUv3p9, SPE_FDS, FGT2, GICv5). The
board-kit bootargs workaround (gap 8, `arm64.nomte`) is not needed for MTE
if the row holds.

## Expectations

QEMU 8.2.2, `-cpu max`, 2 vCPUs, the pinned SDK kernel, `/init` =
`probes/mte-init.c`, 3 boots per row, run by `run_mte.py` from the probe
workflow (`probe-workflow.yml`).

| Row | Check | Expected |
| - | - | - |
| M1 | `main`, `mte=on` | Linux detects MTE (`detected: Memory Tagging Extension`, `hwcap2_mte=1`); HAVEN logs trapped accesses to the MTE registers; the probe's line is not `match=pass mismatch=SEGV_MTESERR` [P, which way it fails is open] |
| M2 | the change, `mte=on` | `hwcap2_mte=1 prctl=0 mmap=ok match=pass mismatch=SEGV_MTESERR`; no trapped access to GCR_EL1, RGSR_EL1, TFSR_EL1 or TFSRE0_EL1; 3 of 3 |
| M3 | the change, `mte=off` | `hwcap2_mte=0`, `PROT_MTE` refused (`mmap=-22`), no MTE trap line: without tag memory QEMU reports less than FEAT_MTE2, so ATA stays 0 [P]; 3 of 3 |
| M4 | the change with the row removed (`control`), `mte=on` | as M1 |
| M5 | host tests, ARM64 builds, the quality gate | pass; `test_boot_protocol.c` gains ID sets with MTE = 1 (no ATA), 2 and 3 (ATA) |
| M6 | CI boots; campaign controls, `linux2`, `linux3` (all `cortex-a72`, no MTE) | pass; 0 verdict changes |
| M7 | trusted code | +2 to +8 code lines |

At `main` the `control` job of the probe workflow cannot run (the row is
not there yet) and is expected to stop at its assertion.

## Results (pull request #308)

Probe runs 50508343064 (`main` plus this record, `42c1c75`) and
50508345916 (the change, `50e6808`), QEMU 8.2.2, 3 boots per job. The
first attempts (50507831243, 50507877549) did not build the probe's
`/init`: the runner lacked `libc6-dev-arm64-cross`, now installed by the
workflow.

| Row | Result |
| - | - |
| M1 | holds: `hwcap2_mte=1 prctl=0 mmap=ok match=pass mismatch=no-fault`, Linux "detected: Memory Tagging Extension", HAVEN logged trapped accesses to GCR_EL1, RGSR_EL1, TFSR_EL1 and TFSRE0_EL1; 3 of 3 [F]. MTE fails silently: a store through the wrong tag goes through. The `control` job stopped at its assertion, as expected at `main` |
| M2 | holds: `hwcap2_mte=1 prctl=0 mmap=ok match=pass mismatch=SEGV_MTESERR`, no MTE register trap; 3 of 3 [F] |
| M3 | holds except one detail: `hwcap2_mte=0 prctl=-22`, no MTE trap, 3 of 3, but `mmap=ok`, not -22: Linux's mmap drops PROT_MTE when the system has no MTE (`arch_calc_vm_prot_bits`); only mprotect refuses it (`arch_validate_prot`) [F, S, Linux `arch/arm64/include/asm/mman.h`]. The prediction was wrong on that point, not on ATA |
| M4 | holds: as M1, 3 of 3 [F] |
| M5 | holds: host tests pass with the new MTE case; CI 50508342698 passes (builds, gate) [F] |
| M6 | holds: controls 6 of 6, `linux2` 3 of 3, `linux3` 6 of 6 against their baselines, 0 verdict changes, 0 disagreements (runs 50507878771, 50507880842, 50507882603) [F] |
| M7 | +4 code lines (the row, two defines) [F] |

The finding is closed for MTE. GCS stays a limit (not expected on these
cores), and whether the CIX P1 reports FEAT_MTE2 is read from its ID
registers at first light.
