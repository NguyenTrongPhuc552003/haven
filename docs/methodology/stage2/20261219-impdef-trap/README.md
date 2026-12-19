# Partitions cannot reach IMPLEMENTATION DEFINED registers (design and expectations)

Finding HC-07 of the independent review of 2026-12-13 (owner's records,
`STABILIZATION.md`): "ACTLR_EL2 never written and HCR_EL2.TIDCP = 0:
partitions may reach shared DSU cluster registers if the firmware allows
it". **[F]** observed, **[S]** source (document or binary named), **[I]**
inference, **[P]** proposal or prediction.

## The problem

HAVEN sets HCR_EL2 to VM, RW, IMO, FMO, AMO and TSC, plus the boot
protocol's bits (`arch/arm64/include/asm/sysregs.h`, `HCR_HAVEN_DEFAULT`);
TIDCP is 0 and ACTLR_EL2 is never written [F, read]. A partition at EL1
then reaches the core's IMPLEMENTATION DEFINED registers as far as the
firmware's ACTLR values allow.

What the cores and the firmware do, from the sources:

1. **Cortex-A720 and Cortex-A520.** The CIX P1's cores (the v7.3 device
   tree in `data/common/linux-dts-cix` names `arm,cortex-a720` and
   `arm,cortex-a520`) [S]. In both TRMs (A720: 102530_0001_04, A.1.18 and
   A.1.25; A520: 102517_0001_04, A.1.16), ACTLR_EL2 and ACTLR_EL3 hold
   per-group enables for EL1 *writes*: bit 0 ACTLREN (CPUACTLR, CMPXACTLR,
   CLUSTERACTLR), bit 1 ECTLREN (CPUECTLR, CMPXECTLR, CLUSTERECTLR), bit 7
   PWREN (CPUPWRCTLR, CLUSTERPWRCTLR, CLUSTERPWRDN, CLUSTERL3*), bit 11
   QOSEN (CLUSTERBUSQOS), bit 12 CLUSTERPMUEN (the cluster PMU registers),
   and on the A720 bit 8 PDPEN (CPUPPMPDPCR), reset UNKNOWN; 0 traps the
   write, 1 lets it through [S]. *Reads* at EL1 are not covered by ACTLR at
   all: the A720 TRM's access pseudocode for IMP_CPUECTLR2_EL1 checks only
   `HCR_EL2.TIDCP` for an EL1 read, and for an EL1 write checks
   `HCR_EL2.TIDCP` first, then ACTLR_EL2, then ACTLR_EL3 [S]. The CLUSTER*
   registers belong to the DynamIQ cluster, shared by every core in it, so
   by both partitions' cores [I].
2. **The CIX firmware sets ACTLR_EL2.CLUSTERPMUEN.** The BL31 in
   `data/common/cix-bios/edk2-non-osi` (commit `e725a1d`,
   `Platform/CIX/Sky1/PackageTool/Firmwares/bootloader2.img`, strings
   "v2.7(release):Beta_2.1.5_release", built Jul 15 2026) does, on both
   its boot paths (offsets 0x1fc0 and 0x2148): `mrs x0, actlr_el3; orr
   x0, x0, #0x1000; msr actlr_el3, x0; mrs x0, actlr_el2; orr x0, x0,
   #0x1000; msr actlr_el2, x0`, and elsewhere (0x54a8) ORs 0x183 into
   ACTLR_EL3 [S, disassembled with `aarch64-linux-gnu-objdump`]. The
   Orange Pi 6 Plus BIOS images (`opi6plus_bios_image_for_linux_20251031.img`
   and `OPI6PLUS_BIOS_1.4_General.bin`, built Sep 4 2025) carry the same
   instruction sequences [S, the same byte patterns found by a scan].
   With HAVEN's TIDCP = 0, a partition can therefore read every
   IMPLEMENTATION DEFINED register and write the cluster PMU registers;
   bit 8 (PDPEN) of ACTLR_EL2 is UNKNOWN from reset and never written by
   this firmware or HAVEN [I, from 1 and 2].

So the finding is real for the board's firmware as shipped [I]: one
partition can program the cluster PMU (shared with the other partition)
and read cluster-wide state, a channel and an interference path HAVEN does
not mediate. Whether the board runs exactly these images is settled at
first light (gate G3).

**Observed first in QEMU [F].** Before this record, the probe below on
`main` (`6c96863`), QEMU 8.2.2, `cortex-a72`, 3 runs: partition A read
`L2CTLR_EL1=0x0000000003000000 CBAR_EL1=0x0000000008000000
CPUECTLR_EL1=0x0`, wrote CPUECTLR_EL1, and HAVEN printed no
trapped-register line.

## The change [P]

HCR_EL2.TIDCP = 1 on every CPU (added to `HCR_HAVEN_DEFAULT`). EL1
accesses to the IMPLEMENTATION DEFINED encodings (op0 = 3, CRn = 11 or 15)
then trap to EL2 before any ACTLR check [S, the pseudocode in 1], and
HAVEN's existing EC 0x18 path reads them as zero, ignores writes and logs
the first four (`src/core/exc/sysreg_trap.c`). ACTLR_EL2 is left as the
firmware set it: with TIDCP = 1 its bits no longer decide anything for
EL1 [I, from 1]. KVM runs Linux guests with TIDCP = 1 as well
(`HCR_GUEST_FLAGS` in Linux 6.6's `kvm_arm.h`, with TACR too) [S], and the CIX P1 device tree
has no DSU PMU node (`arm,dsu-pmu`, the one Linux driver that uses the
cluster PMU registers) [S, searched]: Linux at EL1 is not expected to touch
these registers on QEMU or on the board [I].

Not in this record: EL0 (IMPLEMENTATION DEFINED registers are UNDEFINED
there on these cores, TRM pseudocode) and ACTLR_EL1 (HCR_EL2.TACR stays 0;
on these cores ACTLR_EL1 controls nothing HAVEN depends on [?, to be
checked if it ever matters]).

## Expectations

| Row | Check | Expected |
| - | - | - |
| I1 | the probe on `main` | as observed above: values read, no trapped-register line, 3 of 3 |
| I2 | the probe with the change | `L2CTLR_EL1=0x0`, `CBAR_EL1=0x0`, `CPUECTLR_EL1=0x0`; four trapped-register lines: ISS 0x346c21, 0x307c47, 0x327c65 (reads as zero), 0x327c64 (write ignored); 3 of 3 |
| I3 | host tests, ARM64 builds, the quality gate | pass, nothing else changed |
| I4 | CI's Linux boots (Linux job, R1 bundle, try bundle test) | pass; no trapped-register line for an op0 = 3, CRn = 11 or 15 encoding |
| I5 | campaign controls, `linux2`, `linux3` against their baselines | 0 verdict changes, 0 disagreements |
| I6 | trusted code | +1 to +5 code lines |

Reproduce: `python3 run_probe.py HAVEN_REPO OUT_DIR 3` (needs QEMU,
`aarch64-linux-gnu` binutils and the HAVEN build tools).

## Results (pull request #307)

| Row | Result |
| - | - |
| I1 | holds: at `main` (`6c96863`) the probe read `L2CTLR_EL1=0x0000000003000000 CBAR_EL1=0x0000000008000000 CPUECTLR_EL1=0x0`, no trapped-register line, 3 of 3 [F] |
| I2 | holds: `L2CTLR_EL1=0x0 CBAR_EL1=0x0 CPUECTLR_EL1=0x0`; "trapped system register access" ISS=0x346c21, 0x307c47, 0x327c65 (reads as zero) and 0x327c64 (write ignored), 3 of 3 [F, local, QEMU 8.2.2] |
| I3 | holds after one fix: the first CI run (50507640170) failed the quality gate on two new MAJOR findings, `HCR_TIDCP` shifted by a signed 20 and an unused import in `run_probe.py`; fixed at `f57fde5` (20U, import removed), CI 50508355601 passes [F] |
| I4 | holds: CI's Linux job at `f57fde5` prints no trapped-register line at all [F]; the R1 bundle and try bundle tests run on `main` after the merge |
| I5 | holds: controls 6 of 6, `linux2` 3 of 3, `linux3` 6 of 6 against their baselines, 0 verdict changes, 0 disagreements (runs 50507622858, 50507624939, 50507626863) [F] |
| I6 | one term added to `HCR_HAVEN_DEFAULT` (0 net code lines; the +1 to +5 range overestimated) [F] |

The finding is closed for EL1 on QEMU; on the board the same trap covers
the DSU cluster registers if the firmware is the one examined above,
which first light confirms (gate G3).
