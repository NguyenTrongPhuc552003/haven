/* SPDX-License-Identifier: Apache-2.0 */
/* CIX P1 (Sky1) memory map for HAVEN: Orange Pi 6 Plus, DRAFT (D4).
 *
 * No board yet: compile-only. Every value cites its source in the
 * workspace's read-only data/ folder or in a HAVEN record; "ASSUMPTION"
 * marks a value data/ does not give (docs/methodology/stage2/
 * 20261109-cix-p1-platform/README.md, Part 1). Abbreviations:
 *   sky1.dtsi = data/common/linux-dts-cix/v7.3/arch/arm64/boot/dts/cix/
 *               sky1.dtsi (Linux v7.3)
 *   dsc       = data/common/cix-bios/edk2-platforms (e5cb70f)
 *               Platform/CIX/Sky1/Sky1Common.dsc.inc
 *   MemoryMap.h, InterruptId.h = the same tree, Silicon/CIX/Sky1/Include/
 */
#ifndef HAVEN_PLATFORM_CIX_P1_MEMORY_H
#define HAVEN_PLATFORM_CIX_P1_MEMORY_H

/* PL011 UARTs of the FCH block (sky1.dtsi uart2/uart3; MemoryMap.h
 * UART2_BASE/UART3_BASE; InterruptId.h FCH_INTR_UART2/3_INTERRUPT_ID).
 * UART3 is HAVEN's console (partition plan, decision 5); UART2 is the
 * firmware console and partition A's (D3 grant), never touched by HAVEN. */
#define CIX_UART2_BASE 0x040D0000UL
#define CIX_UART2_INTID 330U /* SPI 298 */
#define CIX_UART3_BASE 0x040E0000UL
/* SPI 299; HAVEN prints polled and never enables it */
#define CIX_UART3_INTID 331U
/* HAVEN's console: UART3, or UART2 in the first-light build
 * (HAVEN_CIX_FIRST_LIGHT, 20261217-board-kit K2): UART2 is on the J135
 * debug header, UART3's pins may need another firmware. Partition A then
 * has no UART, so only HAVEN writes UART2. */
#ifdef HAVEN_CIX_FIRST_LIGHT
#define CIX_HAVEN_CONSOLE_BASE CIX_UART2_BASE
#else
#define CIX_HAVEN_CONSOLE_BASE CIX_UART3_BASE
#endif

/* PL011 reference clock: dsc PL011UartClkInHz = 100000000 for post-silicon
 * boards, which PL011UartClockLib.c returns for every PL011 outside FPGA
 * builds. ASSUMPTION: the Orange Pi 6 Plus firmware keeps it for UART3. */
#define CIX_UART_CLK_HZ 100000000U
#define CIX_UART_BAUD 115200U

/* GIC-700 (sky1.dtsi gic reg; dsc PcdGicDistributorBase and
 * PcdGicRedistributorsBase): 12 redistributor frames of 256 KiB (GICv4
 * frames), found by GICR_TYPER affinity (D2), not by index. */
#define CIX_GIC_DIST_BASE 0x0E010000UL
#define CIX_GIC_REDIST_BASE 0x0E090000UL
#define CIX_GIC_REDIST_SIZE 0x00300000UL

/* SMMUv3 HAVEN owns: the PCIe SMMU (MemoryMap.h SMMU0_BASE), described by
 * the IORT of the Orange Pi firmware images (porting ledger). Event-queue
 * interrupt: Iort.aslc gives SMMU0 PCIEHUB_EXT_TCU_EVENT_Q_IRPT_NS_
 * INTERRUPT_ID = 107 (InterruptId.h). */
#define CIX_SMMU0_BASE 0x0B010000UL
/* ASSUMPTION: the register file is the two 64 KiB pages the SMMUv3
 * architecture defines (Page 0 and Page 1); data/ gives no size. Used by
 * core/mm/stage2.c to keep partitions off HAVEN's SMMU. */
#define CIX_SMMU0_SIZE 0x00020000UL
#define CIX_SMMU0_EVTQ_INTID 107U

/* CPUs: 12 (dsc PcdCoreCount; sky1.dtsi cpu@0 to cpu@b00). MPIDR has the
 * core number in Aff1, Aff0 = 0; firmware boots core 4 (dsc
 * PcdArmPrimaryCore 0x400). The logical map is in platform.c. */
#define CIX_NR_CPUS 12U

/* HAVEN's image at 0xF0000000, 8 MiB (owner decision 2026-11-09, loading
 * study docs/porting/cix-p1-loading.md): in DRAM for every memory size,
 * 2 MiB aligned, above every fixed firmware reservation found. CMake links
 * the image there (HV_LOAD_ADDR). */
#define HAVEN_LOAD_PA 0xF0000000UL
#define HAVEN_SIZE 0x00800000UL /* 8 MiB, as qemu-virt */

/* Partition A, owner decisions (D3 grant-cixp1-v0.json), used by
 * src/core/partition.c since D5. RAM: identity mapped, 2 GiB at 4 GiB;
 * ASSUMPTION until the 16 GB board's EFI memory map. Emulated GIC at the
 * GIC-700's addresses, one 128 KiB redistributor frame per vCPU: 8 vCPUs
 * on logical CPUs 0 to 7 (docs/methodology/stage2/20261112-multi-vcpu-n). */
#define CIX_PART_A_RAM_BASE 0x100000000UL
#define CIX_PART_A_RAM_SIZE 0x80000000UL
#define CIX_PART_A_VGICD_IPA CIX_GIC_DIST_BASE
#define CIX_PART_A_VGICR_IPA CIX_GIC_REDIST_BASE
#define CIX_PART_A_VCPUS 8U

/* The names partition.c takes. UART2 is Linux's console; no read-only
 * region and no DMA grant (D3: no SMMU section). Partition B below, from
 * its own record (docs/methodology/stage2/20261123-cix-p1-partition-b). */
#define PART_A_IPA_BASE CIX_PART_A_RAM_BASE
#define PART_A_PA_BASE CIX_PART_A_RAM_BASE
#define PART_A_SIZE CIX_PART_A_RAM_SIZE
#ifndef HAVEN_CIX_FIRST_LIGHT /* first light: UART2 is HAVEN's console */
#define PART_A_UART_BASE CIX_UART2_BASE
#define PART_A_UART_INTID 330 /* CIX_UART2_INTID, a plain decimal */
#endif
#define PART_A_VGICD_IPA CIX_PART_A_VGICD_IPA
#define PART_A_VGICR_IPA CIX_PART_A_VGICR_IPA
/* Partition A's vCPUs: up to 8, vCPU i on logical CPU i (owner, D3), so
 * its guest MPIDR is the physical one. */
#define PART_A_MAX_VCPUS 8
#define PART_A_CPU(i) ((i) + 0U)

/* Partition B (20261123-cix-p1-partition-b): one CPU, logical 8 (core
 * 0x800, Cortex-A720); 64 MiB at PA 0xE000_0000, inside the free range
 * 0xD100_0000 to 0xF000_0000 of the loading study (to confirm with probe
 * P1); IPA 0x6000_0000 as on qemu-virt, so guest_b.bin is the same image.
 * No UART, no shared memory. */
/* Partition A's Linux images, loaded by haven-boot.efi inside A's RAM
 * (docs/methodology/stage2/20261124-loader-cix-p1): the kernel Image at
 * A's base (HAVEN enters A there), the device tree 8-byte aligned and at
 * most 2 MiB (arm64 boot protocol), the initramfs after it. HAVEN's
 * HAVEN_PART_A_DTB_IPA must be CIX_PART_A_DTB_IPA on this platform. */
#define CIX_PART_A_KERNEL_MAX 0x08000000UL /* 128 MiB */
#define CIX_PART_A_DTB_IPA 0x110000000UL
#define CIX_PART_A_DTB_MAX 0x00200000UL
#define CIX_PART_A_INITRD_IPA 0x111000000UL
#define CIX_PART_A_INITRD_MAX 0x20000000UL /* 512 MiB */
#if defined(HAVEN_PART_A_DTB_IPA) && !defined(__ASSEMBLER__)
_Static_assert(HAVEN_PART_A_DTB_IPA == CIX_PART_A_DTB_IPA,
	       "cix-p1: HAVEN_PART_A_DTB_IPA must be CIX_PART_A_DTB_IPA, "
	       "where haven-boot.efi loads the device tree");
#endif

/* Partition B's first CPU; with design B1, vCPU i on PART_B_CPU_N(i):
 * logical CPUs 8 and 9 (cores 0x800 and 0x900); that 9 is an A720 is to
 * be read on the board, as for 8. */
#define PART_B_CPU 8U
#define PART_B_MAX_VCPUS 2
#define PART_B_CPU_N(i) (PART_B_CPU + (i))
#define PART_B_IPA_BASE 0x60000000UL
#define PART_B_PA_BASE 0xE0000000UL
#define PART_B_SIZE 0x04000000UL

#define CIX_FREE_LOW_BASE 0xD1000000UL /* loading study, 5.2 */
#define CIX_FREE_LOW_END HAVEN_LOAD_PA
_Static_assert(PART_B_PA_BASE >= CIX_FREE_LOW_BASE &&
		       PART_B_PA_BASE + PART_B_SIZE <= CIX_FREE_LOW_END,
	       "partition B's RAM must lie in the free range below HAVEN");
_Static_assert((PART_B_PA_BASE & 0x1FFFFFUL) == 0U &&
		       (PART_B_SIZE & 0x1FFFFFUL) == 0U,
	       "partition B's RAM must be 2 MiB aligned");
_Static_assert(PART_B_PA_BASE + PART_B_SIZE <= PART_A_PA_BASE ||
		       PART_A_PA_BASE + PART_A_SIZE <= PART_B_PA_BASE,
	       "partitions A and B must not overlap");
_Static_assert(PART_B_CPU >= PART_A_MAX_VCPUS &&
		       PART_B_CPU_N(PART_B_MAX_VCPUS - 1U) < CIX_NR_CPUS,
	       "partition B's CPUs must not be any of A's vCPU CPUs");

#endif /* HAVEN_PLATFORM_CIX_P1_MEMORY_H */
