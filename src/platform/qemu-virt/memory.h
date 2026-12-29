#ifndef HAVEN_PLATFORM_QEMU_VIRT_MEMORY_H
#define HAVEN_PLATFORM_QEMU_VIRT_MEMORY_H

/* QEMU virt machine (aarch64) memory map */
#define QEMU_UART_BASE 0x09000000UL

/* HAVEN's own console (CMake HAVEN_CONSOLE_UART): UART0, which partition A
 * also owns, or QEMU virt's second Normal-world PL011, which no partition
 * maps (docs/methodology/stage2/20261109-qemu-console). */
#if defined(HAVEN_CONSOLE_UART) && HAVEN_CONSOLE_UART == 1
#define QEMU_CONSOLE_BASE 0x09040000UL
#else
#define QEMU_CONSOLE_BASE QEMU_UART_BASE
#endif
#define QEMU_GIC_DIST_BASE 0x08000000UL
#define QEMU_GIC_REDIST_BASE 0x080A0000UL
#define QEMU_SMMU_BASE 0x09050000UL /* SMMUv3 for QEMU virt */
#define QEMU_TIMER_FREQ 62500000UL /* 62.5 MHz */
#define QEMU_NR_CPUS 4

/* Sizes of the MMIO HAVEN keeps for itself (core/mm/stage2.c refuses a
 * partition region or DMA window over them), and the GICv3 ITS, which no
 * partition maps. From QEMU's own device list (info qtree, QEMU 11.1) in
 * docs/methodology/stage2/20261102-partition-b/runs/K2/
 * readback-v3-max/qmp.json: arm-gicv3 0x0800_0000 + 0x1_0000 and
 * 0x080A_0000 + 0x8_0000 (4 CPUs x 128 KiB), arm-gicv3-its
 * 0x0808_0000 + 0x2_0000, arm-smmuv3 0x0905_0000 + 0x2_0000. */
#define QEMU_GIC_DIST_SIZE 0x00010000UL
#define QEMU_GIC_REDIST_SIZE (QEMU_NR_CPUS * 0x00020000UL)
#define QEMU_GIC_ITS_BASE 0x08080000UL
#define QEMU_GIC_ITS_SIZE 0x00020000UL
#define QEMU_SMMU_SIZE 0x00020000UL

/* DRAM layout: Haven loads at 0x40000000 */
#define QEMU_DRAM_BASE 0x40000000UL
#define QEMU_DRAM_SIZE 0x80000000UL /* 2 GiB */

/* Haven hypervisor default load address (matches linker HV_LOAD_ADDR).
 * Haven BSS holds the stage-2 page table pool (~5 MB); reserve 8 MB total
 * so partition A's PA base starts cleanly above the hypervisor image. */
#define HAVEN_LOAD_PA 0x80000000UL
#define HAVEN_SIZE 0x00800000UL /* 8 MB - covers text + BSS stage-2 pool */

/* Partition A (Linux-class): 512 MB
 * PA: [0x80800000, 0xA0800000)  IPA: [0x40000000, 0x60000000) */
#define PART_A_IPA_BASE 0x40000000UL
#define PART_A_PA_BASE (HAVEN_LOAD_PA + HAVEN_SIZE)
#define PART_A_SIZE 0x20000000UL

/* Partition A's UART (PL011 UART0, identity mapped) and its SPI; a plain
 * decimal so partition.c can also print it. */
#define PART_A_UART_BASE QEMU_UART_BASE
#define PART_A_UART_INTID 33

/* Emulated GICv3 for a Linux partition A, at QEMU virt's GIC addresses
 * (docs/methodology/stage2/20261104-linux-partition/partition-a.dts). */
#define PART_A_VGICD_IPA 0x08000000ULL
#define PART_A_VGICR_IPA 0x080a0000ULL

/* Partition B's CPU, the first of its vCPUs. Design B1 of
 * 20261128-partition-b-vcpus: vCPU i on PART_B_CPU_N(i), started by HAVEN
 * at boot. With two, CPU 3 is B's, so partition A has at most two vCPUs
 * (partition.c refuses the overlap). */
#define PART_B_CPU 2U
#define PART_B_MAX_VCPUS 2
#define PART_B_CPU_N(i) (PART_B_CPU + (i))

/* Partition A's vCPUs (Linux guest, multi-vcpu.md): at most 3, because
 * CPU 2 is partition B's. vCPU 0 on CPU 0, vCPU 1 on partition.c's
 * PART_A_CPU1 (default 1), vCPU 2 on CPU 3. */
#define PART_A_MAX_VCPUS 3
#define PART_A_CPU(i) ((i) == 0U ? 0U : (i) == 1U ? PART_A_CPU1 : 3U)

/* Partition B (RTOS): 64 MB
 * PA: [0xA0800000, 0xA4800000)  IPA: [0x60000000, 0x64000000)
 * Distinct IPA base from A so cross-partition access faults are detectable. */
#define PART_B_IPA_BASE 0x60000000UL
#define PART_B_PA_BASE (PART_A_PA_BASE + PART_A_SIZE)
#define PART_B_SIZE 0x04000000UL

/* Shared memory: 4 MB */
#define SHARED_PA_BASE (PART_B_PA_BASE + PART_B_SIZE)
#define SHARED_SIZE 0x00400000UL

/* The cluster's shared page (HAVEN_SHARED_PAGE, docs/architecture/
 * cockpit-demo.md W2b): the first 2 MiB block of the shared memory, written
 * by partition B at IPA 0x6400_0000 (just above its RAM) and read-only for
 * partition A at IPA 0x7100_0000 (above A's read-only region). */
#define SHARED_PAGE_PA SHARED_PA_BASE
#define SHARED_PAGE_SIZE 0x00200000UL
#define SHARED_PAGE_A_IPA 0x71000000UL
#define SHARED_PAGE_B_IPA 0x64000000UL

/* The cluster's GPIO (HAVEN_GUEST_B_GPIO, cockpit-demo.md W3): QEMU virt's
 * PL061 (4 KiB at 0x0903_0000), granted to partition B, identity mapped;
 * B drives pin 0 (the control period) and pin 1 (the heartbeat). */
#define PART_B_GPIO_BASE 0x09030000UL
#define PART_B_GPIO_SIZE 0x1000UL

/* Partition A read-only region: 2 MB, one L2 block
 * PA: [0xA4C00000, 0xA4E00000)  IPA: [0x70000000, 0x70200000)
 * Granted read-only so that write-permission drift in the enforced stage-2
 * tables is visible to read-back (A1). Partition A does not use it yet. */
#define PART_A_RO_IPA_BASE 0x70000000UL
#define PART_A_RO_PA_BASE (SHARED_PA_BASE + SHARED_SIZE)
#define PART_A_RO_SIZE 0x00200000UL

/* DMA device granted to partition A: the PCIe function at 00:01.0 (the first
 * -device on the PCIe root bus, e.g. virtio-rng-pci).  QEMU virt facts, from
 * its device tree (dumpdtb, QEMU 11.1): ECAM at 0x40_1000_0000 (reg of
 * pcie@10000000), 32-bit memory window 0x1000_0000 to 0x3EFF_0000, and
 * iommu-map <0 &smmu 0 0x10000>, so the StreamID is the requester ID
 * (bus << 8 | device << 3 | function).
 *   StreamID 8; config page PA 0x40_1000_8000 (4 KB, this function only,
 *   mapped read-only); memory BAR 4 (where QEMU's virtio-pci keeps its
 *   modern registers) placed by Haven at PA 0x1000_0000 (16 KB);
 *   DMA window: IPA [0x5F000000, 0x5F100000) -> PA [0x9F800000, ...), RW,
 *   the last MiB but one of partition A's RAM (the top MiB holds its stack). */
#define QEMU_PCIE_ECAM_BASE 0x4010000000UL
#define PART_A_DMA_SID 8U
#define PART_A_DMA_CFG_PA (QEMU_PCIE_ECAM_BASE + (1UL << 15))
#define PART_A_DMA_BAR 4U
#define PART_A_DMA_BAR_PA 0x10000000UL
#define PART_A_DMA_BAR_SIZE 0x4000UL
#define PART_A_DMA_IPA (PART_A_IPA_BASE + 0x1F000000UL)
#define PART_A_DMA_PA (PART_A_PA_BASE + 0x1F000000UL)
#define PART_A_DMA_SIZE 0x100000UL

#ifdef HAVEN_CAMPAIGN_GRANT2
/* Grant 2 of the evaluation campaign's scenario 3 (a build option, off by
 * default; docs/methodology/stage2/20261119-evaluation-campaign/s3/):
 *   a second DMA device for partition A at 00:1f.7, the last requester ID
 *   of bus 0, so its StreamID 255 is the last one HAVEN's DMA table holds
 *   (HV_ARCH_MAX_DMA_STREAMS - 1, arch/arm64/mm.c) and its DMA VMID the
 *   second, 0xC1; config page PA 0x40_100F_F000, memory BAR 4 at PA
 *   0x1001_0000 (16 KB; not next to the first BAR, or read-back sees the
 *   two stage-2 mappings as one range), DMA window IPA [0x5F100000,
 *   0x5F200000), RW;
 *   partition B owns one SPI: INTID 34, QEMU virt's PL031 RTC, which no
 *   partition uses, routed to partition B's CPU. */
#define PART_A_DMA1_SID 255U
#define PART_A_DMA1_CFG_PA (QEMU_PCIE_ECAM_BASE + (255UL << 12))
#define PART_A_DMA1_BAR 4U
#define PART_A_DMA1_BAR_PA 0x10010000UL
#define PART_A_DMA1_BAR_SIZE 0x4000UL
#define PART_A_DMA1_IPA (PART_A_IPA_BASE + 0x1F100000UL)
#define PART_A_DMA1_PA (PART_A_PA_BASE + 0x1F100000UL)
#define PART_A_DMA1_SIZE 0x100000UL
#define PART_B_SPI_INTID 34
#endif

#endif /* HAVEN_PLATFORM_QEMU_VIRT_MEMORY_H */
