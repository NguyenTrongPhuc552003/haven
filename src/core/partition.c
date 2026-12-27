/* SPDX-License-Identifier: Apache-2.0 */
/*
 * src/core/partition.c - Haven static partition launcher.
 *
 * Called from haven_init() in src/core/init.c after all isolation
 * policy modules are initialized.  Sets up memory, IRQs, and CPU
 * time budgets for two partitions, then on ARM64 performs ERET into
 * partition A's entry point.
 *
 * On host (unit-test) builds HAVEN_ARCH_ARM64 is not defined; the
 * function validates the policy configuration and returns without
 * launching any real guest.
 *
 * Ownership summary (Phase 3 / QEMU virt):
 *   Partition A  - Linux-class guest, CPUs 0-1, 512 MB, 8/10 ms budget
 *   Partition B  - RTOS guest,        CPU  2,  64 MB,  2/10 ms budget
 *
 * Hardware assumption: all addresses below are QEMU virt defaults.
 *   Override at build time by defining HAVEN_PLATFORM_IMX95_DEVKIT
 *   (Phase 4) or similar to pull in a different memory.h.
 */

#include <haven/budget_sched.h>
#include <haven/cpu_state.h>
#include <haven/irq_ownership.h>
#include <haven/psci.h>
#include <haven/smmu.h>
#include <haven/stage2.h>
#include <haven/types.h>
#include <stdint.h>

#ifdef HAVEN_ARCH_ARM64
#include "drivers/pci/ecam.h"
#endif

/* Platform memory layout: partition A's RAM, UART and emulated GIC, and
 * optionally a read-only region, a DMA grant and partition B
 * (docs/methodology/stage2/20261109-d5-platform-layout, Step 2). QEMU
 * virt unless the platform has its own (the legacy i.MX builds keep
 * QEMU's). The -I. flag in ARM64_CFLAGS makes the root the first extra
 * search directory, so "src/platform/..." resolves from the repository
 * root. */
#if defined(HAVEN_PLATFORM_CIX_P1)
#include "src/platform/cix-p1/memory.h"
#else
#include "src/platform/qemu-virt/memory.h"
#endif

#define HV_STR_(x) #x
#define HV_STR(x) HV_STR_(x)

/* -----------------------------------------------------------------------
 * Partition IDs - must be non-zero and unique (stage2.c contract)
 * ----------------------------------------------------------------------- */

#define PARTITION_A_ID 1U /* Linux-class guest */
#define PARTITION_B_ID 2U /* RTOS guest        */

/* -----------------------------------------------------------------------
 * Stage-2 memory regions
 *
 * Each partition has its own stage-2 table; they may share the same IPA
 * range (the current stage2.c only enforces *PA* non-overlap).
 *
 * Partition A: 512 MB  PA [0x80800000, 0xA0800000)  IPA 0x40000000
 *              2 MB    PA [0xA4C00000, 0xA4E00000)  IPA 0x70000000 (read-only)
 * Partition B:  64 MB  PA [0xA0800000, 0xA4800000)  IPA 0x60000000
 * (values for qemu-virt; see src/platform/qemu-virt/memory.h)
 * ----------------------------------------------------------------------- */

static const struct hv_mem_region part_a_regions[] = {
	{
		.ipa_base = PART_A_IPA_BASE,
		.pa_base = PART_A_PA_BASE,
		.size = PART_A_SIZE,
		.attrs = HV_MEM_RWX, /* Normal WB, read/write/execute */
	},
#ifdef PART_A_UART_BASE /* none in cix-p1's first-light build */
	/* Partition A's PL011 MMIO - identity-mapped so the guest can print.
	 * The device is owned by partition A; partition B has no UART mapping,
	 * so a B→UART access would fault at stage-2. */
	{
		.ipa_base = PART_A_UART_BASE,
		.pa_base = PART_A_UART_BASE,
		.size = 0x1000UL, /* 4 KB MMIO page */
		.attrs = HV_MEM_DEVICE_RW, /* Device nGnRE, never executable */
	},
#endif
#ifdef PART_A_RO_IPA_BASE
	/* Read-only Normal memory, never executable. Partition A does not
	 * touch it; it lets read-back (A1) see write-permission drift. */
	{
		.ipa_base = PART_A_RO_IPA_BASE,
		.pa_base = PART_A_RO_PA_BASE,
		.size = PART_A_RO_SIZE,
		.attrs = HV_MEM_R,
	},
#endif
#ifdef HAVEN_SHARED_PAGE
	/* The cluster's shared page, read-only here: B is its only writer
	 * (cockpit-demo.md W2b; single-writer rule in core/mm/stage2.c). */
	{
		.ipa_base = SHARED_PAGE_A_IPA,
		.pa_base = SHARED_PAGE_PA,
		.size = SHARED_PAGE_SIZE,
#ifdef HAVEN_SHARED_PAGE_A_RW
		/* Negative control only: a second writer, which admission
		 * must refuse (20261227-shared-page, case P1). */
		.attrs = HV_MEM_R | HV_MEM_W,
#else
		.attrs = HV_MEM_R,
#endif
		.flags = HV_REGION_SHARED,
	},
#endif
};

#ifdef PART_B_SIZE
static const struct hv_mem_region part_b_regions[] = {
	{
		.ipa_base = PART_B_IPA_BASE,
		.pa_base = PART_B_PA_BASE,
		.size = PART_B_SIZE,
		.attrs = HV_MEM_RWX,
	},
#ifdef HAVEN_GUEST_B_GPIO
	/* The cluster's GPIO (PL061), B's alone (cockpit-demo.md W3). */
	{
		.ipa_base = PART_B_GPIO_BASE,
		.pa_base = PART_B_GPIO_BASE,
		.size = PART_B_GPIO_SIZE,
		.attrs = HV_MEM_DEVICE_RW,
	},
#endif
#ifdef HAVEN_SHARED_PAGE
	/* The cluster's shared page, written by B, never executable. */
	{
		.ipa_base = SHARED_PAGE_B_IPA,
		.pa_base = SHARED_PAGE_PA,
		.size = SHARED_PAGE_SIZE,
		.attrs = HV_MEM_R | HV_MEM_W,
		.flags = HV_REGION_SHARED,
	},
#endif
};
#endif

static const struct hv_partition_mem part_a_mem_cfg = {
	.partition_id = PARTITION_A_ID,
	.regions = part_a_regions,
	/* DRAM + UART MMIO (+ read-only region) */
	.region_count = sizeof(part_a_regions) / sizeof(part_a_regions[0]),
};

/* -----------------------------------------------------------------------
 * DMA grants
 *
 * A grant gives a partition one device: its hardware StreamID gets a DMA
 * window (device address -> physical address inside the partition, with
 * access rights), and only once the SMMU enforces that window are the
 * device's registers mapped into the partition.  If the SMMU cannot
 * enforce it (e.g. no stage 2), or the device is absent, the device is
 * withheld: its stream stays aborted and its registers stay unmapped.  The
 * partition learns which grants are in force from a bit mask in x0 at entry.
 *
 * For a PCI function Haven places the memory BAR itself and turns on bus
 * mastering only once the window is enforced; the partition gets the
 * function's config page read-only, so it cannot move the BAR or change the
 * command register (writes fault at stage 2).
 *
 * The window uses the partition's own addresses (IOVA = IPA), so a device
 * and the partition name the same buffer the same way.
 * ----------------------------------------------------------------------- */

#ifdef PART_A_DMA_SID /* the platform grants partition A a DMA device */
#define GUEST_ARG_DMA0 (1UL << 0) /* x0 bit: grant 0 is in force */
#define GUEST_ARG_DMA1 (1UL << 1) /* x0 bit: grant 1 (grant 2 builds) */

struct part_dma_grant {
	hv_u32 partition_id;
	hv_u16 streamid;
	hv_u64 iova;
	hv_u64 size;
	hv_u64 pa;
	hv_dma_access_t access;
	hv_u64 cfg_pa; /* PCI config page (0: not a PCI function) */
	hv_u32 bar; /* memory BAR Haven places */
	hv_u64 bar_pa;
	hv_u64 bar_size;
	const struct hv_mem_region *mmio;
	hv_u32 mmio_count;
	hv_u64 guest_flag;
};

static const struct hv_mem_region part_a_dma_mmio[] = {
	{
		.ipa_base = PART_A_DMA_CFG_PA,
		.pa_base = PART_A_DMA_CFG_PA,
		.size = 0x1000UL, /* config space of 00:01.0 only */
		.attrs = HV_MEM_DEVICE | HV_MEM_R, /* read-only */
	},
	{
		.ipa_base = PART_A_DMA_BAR_PA,
		.pa_base = PART_A_DMA_BAR_PA,
		.size = PART_A_DMA_BAR_SIZE,
		.attrs = HV_MEM_DEVICE_RW,
	},
};

#ifdef HAVEN_CAMPAIGN_GRANT2 /* scenario 3's second device (memory.h) */
static const struct hv_mem_region part_a_dma1_mmio[] = {
	{
		.ipa_base = PART_A_DMA1_CFG_PA,
		.pa_base = PART_A_DMA1_CFG_PA,
		.size = 0x1000UL,
		.attrs = HV_MEM_DEVICE | HV_MEM_R,
	},
	{
		.ipa_base = PART_A_DMA1_BAR_PA,
		.pa_base = PART_A_DMA1_BAR_PA,
		.size = PART_A_DMA1_BAR_SIZE,
		.attrs = HV_MEM_DEVICE_RW,
	},
};
#endif

static const struct part_dma_grant dma_grants[] = {
	{
		.partition_id = PARTITION_A_ID,
		.streamid = PART_A_DMA_SID,
		.iova = PART_A_DMA_IPA,
		.size = PART_A_DMA_SIZE,
		.pa = PART_A_DMA_PA,
		.access = HV_DMA_RW,
		.cfg_pa = PART_A_DMA_CFG_PA,
		.bar = PART_A_DMA_BAR,
		.bar_pa = PART_A_DMA_BAR_PA,
		.bar_size = PART_A_DMA_BAR_SIZE,
		.mmio = part_a_dma_mmio,
		.mmio_count = 2U,
		.guest_flag = GUEST_ARG_DMA0,
	},
#ifdef HAVEN_CAMPAIGN_GRANT2
	{
		.partition_id = PARTITION_A_ID,
		.streamid = PART_A_DMA1_SID,
		.iova = PART_A_DMA1_IPA,
		.size = PART_A_DMA1_SIZE,
		.pa = PART_A_DMA1_PA,
		.access = HV_DMA_RW,
		.cfg_pa = PART_A_DMA1_CFG_PA,
		.bar = PART_A_DMA1_BAR,
		.bar_pa = PART_A_DMA1_BAR_PA,
		.bar_size = PART_A_DMA1_BAR_SIZE,
		.mmio = part_a_dma1_mmio,
		.mmio_count = 2U,
		.guest_flag = GUEST_ARG_DMA1,
	},
#endif
};

/* Apply every DMA grant; returns the x0 bits for partition_id. */
static hv_u64 apply_dma_grants(hv_u32 partition_id)
{
	extern void hv_printk(const char *fmt, ...);
	hv_u64 flags = 0U;

	for (hv_u32 i = 0U; i < sizeof(dma_grants) / sizeof(dma_grants[0]);
	     ++i) {
		const struct part_dma_grant *g = &dma_grants[i];
		struct hv_partition_mem mmio = {
			.partition_id = g->partition_id,
			.regions = g->mmio,
			.region_count = g->mmio_count,
		};
		hv_status_t rc;

		if (g->partition_id != partition_id) {
			continue;
		}
		rc = HV_OK;
#ifdef HAVEN_ARCH_ARM64
		if (g->cfg_pa != 0U) {
			if (!pci_ecam_present((uintptr_t)g->cfg_pa)) {
				hv_printk(
					"HAVEN: DMA grant SID %u -> partition "
					"%u withheld: device absent\n",
					(unsigned)g->streamid,
					(unsigned)g->partition_id);
				continue;
			}
			rc = pci_ecam_place_bar((uintptr_t)g->cfg_pa, g->bar,
						g->bar_pa, g->bar_size);
		}
#endif
		if (rc == HV_OK) {
			rc = hv_smmu_assign_streamid(g->partition_id,
						     g->streamid);
		}
		if (rc == HV_OK) {
			rc = hv_smmu_configure_dma_window(g->streamid, g->iova,
							  g->size, g->pa,
							  g->access);
			if (rc == HV_OK) {
#ifdef HAVEN_ARCH_ARM64
				/* Window enforced: now the device may master. */
				if (g->cfg_pa != 0U) {
					pci_ecam_enable((uintptr_t)g->cfg_pa);
				}
#endif
				rc = hv_stage2_add_regions(&mmio);
				if (rc != HV_OK) {
					(void)hv_smmu_revoke_dma_access(
						g->streamid);
				}
			} else {
				(void)hv_smmu_release_streamid(g->streamid);
			}
		}
		if (rc != HV_OK) {
			hv_printk("HAVEN: DMA grant SID %u -> partition %u "
				  "withheld (rc=%d)\n",
				  (unsigned)g->streamid,
				  (unsigned)g->partition_id, (int)rc);
			continue;
		}
		hv_printk("HAVEN: DMA grant SID %u -> partition %u: "
			  "IOVA 0x%lx size 0x%lx\n",
			  (unsigned)g->streamid, (unsigned)g->partition_id,
			  (unsigned long)g->iova, (unsigned long)g->size);
		flags |= g->guest_flag;
	}
	return flags;
}
#else
static hv_u64 apply_dma_grants(hv_u32 partition_id)
{
	(void)partition_id;
	return 0U; /* no DMA grant on this platform */
}
#endif

#ifdef PART_B_SIZE
static const struct hv_partition_mem part_b_mem_cfg = {
	.partition_id = PARTITION_B_ID,
	.regions = part_b_regions,
	.region_count = sizeof(part_b_regions) / sizeof(part_b_regions[0]),
};
#endif

/* -----------------------------------------------------------------------
 * IRQ routing
 *
 * QEMU virt, aarch64 (INTIDs):
 *   33 - PL011 UART0, SPI 1: partition A, routed to CPU 0
 *   27 - EL1 virtual timer, PPI: partition B, on CPU 2 only
 *
 * A PPI is private to one CPU: it is owned per (INTID, CPU) and enabled in
 * that CPU's redistributor only.  It still needs an ownership entry: with
 * HCR_EL2.IMO set the physical interrupt traps to Haven, which injects it
 * only into the partition that owns it on that CPU (earlier versions of
 * this comment said a PPI needed none; the timer then never reached B).
 *
 * Interrupt ownership is exclusive: once assigned to a partition no
 * other partition can claim the same IRQ (hv_irq_assign contract).
 * ----------------------------------------------------------------------- */

/* vCPUs of partition A (CMake HAVEN_PART_A_VCPUS, multi-vcpu.md), each
 * pinned to the physical CPU PART_A_CPU(i) of the platform's memory.h (at
 * most PART_A_MAX_VCPUS). vCPU i's guest MPIDR is logical CPU i's
 * (the device tree's cpu node i) wherever it runs. */
#ifndef HAVEN_PART_A_VCPUS
#define HAVEN_PART_A_VCPUS 1
#endif
#if HAVEN_PART_A_VCPUS < 1 || HAVEN_PART_A_VCPUS > PART_A_MAX_VCPUS
#error "HAVEN_PART_A_VCPUS must be from 1 to the platform's PART_A_MAX_VCPUS"
#endif
#if HAVEN_PART_A_VCPUS > 1 && !defined(HAVEN_PART_A_DTB_IPA)
#error "a multi-vCPU partition A needs a Linux guest (HAVEN_PART_A_DTB_IPA)"
#endif
/* qemu-virt's knob: the physical CPU of vCPU 1 (SMP2 pinning cases). */
#ifndef PART_A_CPU1
#define PART_A_CPU1 1U
#endif
#if HAVEN_PART_A_VCPUS > 1 && PART_A_CPU(1U) == 0
#error "vCPU 1 must not be on CPU 0 (vCPU 0)"
#endif
#if HAVEN_PART_A_VCPUS > 2 && PART_A_CPU(1U) == PART_A_CPU(2U)
#error "vCPUs 1 and 2 must not share a CPU"
#endif

/* vCPUs of partition B (CMake HAVEN_PART_B_VCPUS, design B1 of
 * 20261128-partition-b-vcpus): HAVEN starts each at boot on PART_B_CPU_N(i);
 * they share B's memory and send no interrupts to each other. */
#ifndef HAVEN_PART_B_VCPUS
#define HAVEN_PART_B_VCPUS 1
#endif
#ifdef PART_B_SIZE
#if HAVEN_PART_B_VCPUS < 1 || HAVEN_PART_B_VCPUS > PART_B_MAX_VCPUS
#error "HAVEN_PART_B_VCPUS must be from 1 to the platform's PART_B_MAX_VCPUS"
#endif
/* A CPU runs vCPUs of one partition only (A's first three are checked;
 * cix-p1's memory.h places B above all of A's). */
#define PART_B_ON_A(j)                                                     \
	(HAVEN_PART_B_VCPUS > (j) &&                                       \
	 (PART_A_CPU(0U) == PART_B_CPU_N(j) ||                             \
	  (HAVEN_PART_A_VCPUS > 1 && PART_A_CPU(1U) == PART_B_CPU_N(j)) || \
	  (HAVEN_PART_A_VCPUS > 2 && PART_A_CPU(2U) == PART_B_CPU_N(j))))
_Static_assert(PART_B_MAX_VCPUS <= 2,
	       "PART_B_ON_A is checked for B's first two vCPUs only");
_Static_assert(!PART_B_ON_A(0U) && !PART_B_ON_A(1U),
	       "a CPU would run vCPUs of partitions A and B");
#endif
#ifdef HAVEN_PART_A_DTB_IPA
_Static_assert(HAVEN_PART_A_DTB_IPA >= PART_A_IPA_BASE &&
		       HAVEN_PART_A_DTB_IPA < PART_A_IPA_BASE + PART_A_SIZE,
	       "the device tree IPA must lie in partition A's RAM");
#endif

static const struct hv_irq_route part_a_irqs[] = {
#ifdef PART_A_UART_INTID
	{.irq_id = PART_A_UART_INTID,
	 .owner_partition_id = PARTITION_A_ID,
	 .target_cpu = 0U},
#endif
#ifdef HAVEN_PART_A_DTB_IPA
	/* Linux guest: its architected timer is the EL1 virtual timer on
	 * CPU 0 (partition B owns the same PPI on CPU 2). */
	{.irq_id = 27U, .owner_partition_id = PARTITION_A_ID, .target_cpu = 0U},
/* vCPUs 1 to N-1: the same PPI on their CPUs (partitions_launch) */
#endif
};

#ifdef PART_B_SIZE /* the platform gives partition B memory and a CPU */
#define PART_B_READY_US 100000U /* a B CPU's ready deadline after CPU_ON */
#define PART_B_VTIMER_PPI 27U

/* vCPU 0's timer PPI; vCPUs 1 to N-1 get the same PPI on their CPUs in
 * partitions_launch (part_b_vtimer_assign). */
static const struct hv_irq_route part_b_irqs[] = {
	{.irq_id = PART_B_VTIMER_PPI,
	 .owner_partition_id = PARTITION_B_ID,
	 .target_cpu = PART_B_CPU},
};
#endif

#ifdef PART_B_SPI_INTID /* grant 2 (memory.h): B owns one SPI */
static const struct hv_irq_route part_b_spi = {.irq_id = PART_B_SPI_INTID,
					       .owner_partition_id =
						       PARTITION_B_ID,
					       .target_cpu = PART_B_CPU};
#endif

/* -----------------------------------------------------------------------
 * CPU time budgets  (10 ms period, static allocation)
 *
 *   Partition A: 8 ms / 10 ms  (80% - Linux-class latency-tolerant)
 *   Partition B: 2 ms / 10 ms  (20% - RTOS hard-deadline), or none with
 *                HAVEN_PART_B_BUDGET_OFF (B then runs unthrottled on its
 *                own CPUs; 20261227-crash-containment)
 *
 * Both period_ns > budget_ns satisfies the hv_budget_set() pre-condition.
 * ----------------------------------------------------------------------- */

static const struct hv_budget part_a_budget = {
	.partition_id = PARTITION_A_ID,
	.period_ns = 10000000ULL, /* 10 ms */
	.budget_ns = 8000000ULL, /*  8 ms */
};

#if defined(PART_B_SIZE) && !defined(HAVEN_PART_B_BUDGET_OFF)
static const struct hv_budget part_b_budget = {
	.partition_id = PARTITION_B_ID,
	.period_ns = 10000000ULL, /* 10 ms */
	.budget_ns = 2000000ULL, /*  2 ms */
};
#endif

/* -----------------------------------------------------------------------
 * ARM64 ERET stub - defined in arch/arm64/partition.S
 * Transfers control from EL2 to EL1 at the given entry PA.
 * This function does NOT return.
 * ----------------------------------------------------------------------- */

#ifdef HAVEN_ARCH_ARM64
extern void hv_arch_start_partition(uintptr_t entry, uintptr_t sp,
				    uintptr_t arg);
extern void hv_arch_stage2_enable(uint32_t partition_id, uint32_t vmid);
extern void hv_arch_secondary_start(uint32_t cpu_id,
				    void (*entry_fn)(uint64_t cpu_id));
extern int hv_arch_psci_cpu_on(uint64_t target_mpidr, uintptr_t entry_pa);
extern uint64_t hv_arch_logical_mpidr(uint32_t cpu);
#define HV_ARCH_NO_CPU 0xffffffffUL /* HV_CPU_INVALID, asm/cpu_map.h */
extern int hv_arch_cpu_wait_ready(uint32_t cpu, uint32_t *reason,
				  uint64_t timeout_us);
extern int hv_arch_cpu_report_ready(uint32_t cpu);
extern void hv_arch_cpu_report_failed(uint32_t cpu, uint32_t reason);
/* HV_CPU_FAIL_IRQ and HV_CPU_FAIL_BUDGET, asm/cpu_map.h */
#define PART_FAIL_IRQ 1U
#define PART_FAIL_BUDGET 2U
extern void hv_arch_budget_stop(uint32_t cpu);
static void part_stop_if_stopping(hv_u32 partition)
	__attribute__((unused)); /* not called with A on one vCPU and no B */
extern int hv_arch_budget_start(uint32_t cpu, uint64_t budget_ns,
				uint64_t period_ns);
extern void hv_arch_set_cpu_partition(uint32_t cpu, hv_u32 partition);
extern void hv_arch_set_cpu_state(hv_u32 state); /* haven/cpu_state.h */
extern void hv_arch_cpu_init(void);
extern void hv_arch_phys_irq_cpu_init(void);
extern uint32_t hv_arch_cpu_id(void);
/* Symbol defined in arch/arm64/boot.S - the secondary CPU spin-loop entry */
extern void secondary_entry(void);

/* A secondary CPU that runs no partition: no partition on its CPU, waiting
 * for events for ever. */
__attribute__((noreturn, unused)) static void secondary_park(void)
{
	hv_arch_set_cpu_partition(hv_arch_cpu_id(), 0U);
	hv_arch_set_cpu_state(HV_CPU_STATE_PARKED);
	for (;;)
		__asm__ volatile("wfe");
}

/* A secondary whose set-up failed: it says why, so the primary stops
 * waiting (20261203-failed-setup-report), then parks. */
__attribute__((noreturn, unused)) static void secondary_fail(uint64_t cpu_id,
							     uint32_t why)
{
	hv_arch_cpu_report_failed((uint32_t)cpu_id, why);
	secondary_park();
}

/* "interrupts" or "budget", for the primary's log line. */
__attribute__((unused)) static const char *fail_name(uint32_t why)
{
	if (why == PART_FAIL_IRQ)
		return "interrupts";
	return why == PART_FAIL_BUDGET ? "budget" : "unknown";
}

#ifdef PART_B_SIZE
/*
 * partition_b_secondary_cpu_init - runs on CPU 2 after PSCI wakeup.
 *
 * Enables stage-2 translation for Partition B and ERETSs into
 * Partition B's EL1 entry point.  This function never returns.
 */
/* B's vCPU index on physical CPU cpu, or -1. */
static int part_b_index(hv_u32 cpu)
{
	for (hv_u32 i = 0; i < HAVEN_PART_B_VCPUS; i++)
		if (PART_B_CPU_N(i) == cpu)
			return (int)i;
	return -1;
}

__attribute__((noreturn)) static void
partition_b_secondary_cpu_init(uint64_t cpu_id)
{
	int index = part_b_index((hv_u32)cpu_id);

	hv_arch_set_cpu_state(HV_CPU_STATE_SETUP);
	/* Per-CPU EL2 state first (FINDINGS B2).  A CPU started by PSCI
	 * CPU_ON enters EL2 with HCR_EL2, VTCR_EL2 and VBAR_EL2 at their reset
	 * values: in QEMU HCR_EL2.RW = 0 made the ERET below an illegal
	 * exception return, and CPU 2 looped on undefined-instruction
	 * exceptions at VBAR_EL2 = 0 without ever running partition B. */
	hv_arch_cpu_init();
	hv_arch_phys_irq_cpu_init();

	hv_arch_stage2_enable(PARTITION_B_ID, PARTITION_B_ID);
	hv_arch_set_cpu_partition(hv_arch_cpu_id(), PARTITION_B_ID);

	/* A CPU that is not B's parks. */
	if (index < 0 || hv_arch_cpu_id() != cpu_id)
		secondary_park();

	/* The guest finds its vCPU index in MPIDR_EL1.Aff0 (bit 31 is RES1);
	 * index >= 0 here. */
	const hv_u64 vmpidr = (hv_u64)(hv_u32)index | 0x80000000ULL;
	__asm__ volatile("msr vmpidr_el2, %0" : : "r"(vmpidr));

	/* Firmware's CPU_ON may have reset this CPU's redistributor after CPU 0
	 * enabled B's PPIs on it (TF-A does; 20261122-firmware-redistributor).
	 * Before the budget start, which enables HAVEN's own timer PPI. */
	if (hv_irq_cpu_online((uint32_t)cpu_id) != HV_OK)
		secondary_fail(cpu_id, PART_FAIL_IRQ);

	/* The CPU's interrupts and budget are set up before it reports ready,
	 * so "ready" means enforced (20261201-ready-after-setup); a CPU whose
	 * budget does not start reports that instead (20261203). */
#ifndef HAVEN_PART_B_BUDGET_OFF
	if (!hv_arch_budget_start((uint32_t)cpu_id, part_b_budget.budget_ns,
				  part_b_budget.period_ns))
		secondary_fail(cpu_id, PART_FAIL_BUDGET);
#endif

	/* FINDINGS B3: enter B only on the primary's go; a CPU that reports
	 * after the primary gave up stops its budget and parks. */
	if (!hv_arch_cpu_report_ready((uint32_t)cpu_id)) {
		hv_arch_budget_stop((uint32_t)cpu_id);
		secondary_park();
	}

	/* ERET to Partition B entry at its IPA base, unless B is stopping. */
	part_stop_if_stopping(PARTITION_B_ID);
	hv_arch_set_cpu_state(HV_CPU_STATE_RUNNING);
	hv_arch_start_partition(
		(uintptr_t)PART_B_IPA_BASE,
		(uintptr_t)(PART_B_IPA_BASE + PART_B_SIZE - 0x1000UL), 0UL);

	/* Unreachable */
	__builtin_unreachable();
}
#endif /* PART_B_SIZE */
#endif

extern void hv_panic(const char *msg);

#if defined(HAVEN_PART_A_DTB_IPA) && defined(HAVEN_ARCH_ARM64)
/* -----------------------------------------------------------------------
 * Linux guest (L3): emulated GICv3 distributor and redistributor for
 * partition A's one vCPU, at the addresses of its device tree
 * (docs/methodology/stage2/20261104-linux-partition/partition-a.dts).
 * ----------------------------------------------------------------------- */
#include <haven/mmio.h>
#include <haven/vgic.h>

/* PART_A_VGICD_IPA, PART_A_VGICR_IPA: the platform's memory.h */

extern hv_status_t gic_v3_enable_irq(uint32_t irq);
extern hv_status_t gic_v3_disable_irq(uint32_t irq);
extern hv_status_t gic_v3_enable_ppi(uint32_t cpu, uint32_t irq);
extern hv_status_t gic_v3_disable_ppi(uint32_t cpu, uint32_t irq);

static struct hv_vgic part_a_vgic[HAVEN_PART_A_VCPUS];
/* Each CPU registers the distributor and every vCPU's redistributor
 * frame (Linux scans them for its own affinity). */
_Static_assert(HAVEN_PART_A_VCPUS *(HAVEN_PART_A_VCPUS + 1) <=
		       HV_MMIO_MAX_REGIONS,
	       "HV_MMIO_MAX_REGIONS too small for partition A's vCPUs");

static int part_a_owns(hv_u32 cpu, hv_u32 intid)
{
	return hv_irq_owner_on(intid, cpu) == PARTITION_A_ID;
}

static void part_a_hw_enable(hv_u32 cpu, hv_u32 intid, int on)
{
	if (intid < 32U)
		(void)(on ? gic_v3_enable_ppi(cpu, intid) :
			    gic_v3_disable_ppi(cpu, intid));
	else
		(void)(on ? gic_v3_enable_irq(intid) :
			    gic_v3_disable_irq(intid));
}

#if HAVEN_PART_A_VCPUS > 1
#include <haven/sysreg_trap.h>

#define PART_A_READY_US 100000U /* vCPU's CPU ready deadline after CPU_ON */
#define PART_A_ON_RETRIES 50U /* firmware CPU_ON retries on ALREADY_ON */
#define PART_A_ON_RETRY_US 2000U

extern void hv_spin_lock(volatile uint32_t *lock);
extern void hv_spin_unlock(volatile uint32_t *lock);
extern int hv_arch_cpu_prepare_start(uint32_t cpu, uint64_t timeout_us);
extern void hv_arch_cpu_off_self(uint32_t cpu);
extern void hv_arch_delay_us(uint64_t us);

_Static_assert(HAVEN_PART_A_VCPUS <= HV_PSCI_MAX_VCPUS,
	       "HV_PSCI_MAX_VCPUS too small for partition A's vCPUs");
static struct hv_vgic *part_a_peers[HAVEN_PART_A_VCPUS]; /* filled at setup */
static struct hv_psci_vcpus part_a_vcpus;
static hv_u64 part_a_entry[HAVEN_PART_A_VCPUS];
static hv_u64 part_a_context[HAVEN_PART_A_VCPUS];
static volatile uint32_t part_a_gic_lock;

/* Both vCPUs reach the distributor model and every redistributor frame
 * (Linux scans the frames for its own affinity): one lock serialises the
 * model updates. */
static int part_a_gicd(void *ctx, hv_u64 off, hv_u32 size, int write,
		       hv_u64 *val)
{
	int r;

	hv_spin_lock(&part_a_gic_lock);
	r = hv_vgic_gicd_access(ctx, off, size, write, val);
	hv_spin_unlock(&part_a_gic_lock);
	return r;
}

static int part_a_gicr(void *ctx, hv_u64 off, hv_u32 size, int write,
		       hv_u64 *val)
{
	int r;

	hv_spin_lock(&part_a_gic_lock);
	r = hv_vgic_gicr_access(ctx, off, size, write, val);
	hv_spin_unlock(&part_a_gic_lock);
	/* SMP3: SGIs that were pending while disabled, now enabled */
	if (write)
		hv_vgic_deliver_sgis(hv_vgic_for_cpu(hv_arch_cpu_id()), ctx,
				     hv_vgic_sgi_take(ctx));
	return r;
}
#define PART_A_GICD part_a_gicd
#define PART_A_GICR part_a_gicr

/* vCPU table of the partition running on `cpu`, for PSCI
 * (el2_exceptions.c), or NULL for a partition with one vCPU. */
/* vCPU of partition A pinned to physical CPU `cpu`, or -1. */
static int part_a_index(hv_u32 cpu)
{
	for (hv_u32 i = 0; i < HAVEN_PART_A_VCPUS; i++)
		if (PART_A_CPU(i) == cpu)
			return (int)i;
	return -1;
}

struct hv_psci_vcpus *hv_partition_vcpus(hv_u32 cpu)
{
	return part_a_index(cpu) >= 0 ? &part_a_vcpus : NULL;
}

/* Runs on the CPU a vCPU is pinned to, after the PSCI CPU_ON HAVEN issued
 * for it: per-CPU EL2 state, then partition A at the entry the guest gave,
 * as partition_b_secondary_cpu_init does for B. */
__attribute__((noreturn)) static void
partition_a_secondary_cpu_init(uint64_t cpu_id)
{
	int index = part_a_index((hv_u32)cpu_id);

	hv_arch_set_cpu_state(HV_CPU_STATE_SETUP);
	hv_arch_cpu_init();
	hv_arch_phys_irq_cpu_init();
	hv_arch_stage2_enable(PARTITION_A_ID, PARTITION_A_ID);
	/* The guest sees the vCPU's MPIDR from the table (bit 31 is RES1),
	 * whichever physical CPU it is pinned to. */
	if (index > 0)
		__asm__ volatile(
			"msr vmpidr_el2, %0"
			:
			: "r"(part_a_vcpus.mpidr[index] | (1ULL << 31)));
	hv_arch_set_cpu_partition(hv_arch_cpu_id(), PARTITION_A_ID);
	if (index <= 0 || hv_arch_cpu_id() != cpu_id)
		secondary_park();
	/* As for partition B: what HAVEN programmed for this CPU, replayed,
	 * and the budget started, before the ready report. */
	if (hv_irq_cpu_online((hv_u32)cpu_id) != HV_OK)
		secondary_fail(cpu_id, PART_FAIL_IRQ);
	if (!hv_arch_budget_start((uint32_t)cpu_id, part_a_budget.budget_ns,
				  part_a_budget.period_ns))
		secondary_fail(cpu_id, PART_FAIL_BUDGET);
	if (!hv_arch_cpu_report_ready((uint32_t)cpu_id)) {
		hv_arch_budget_stop((uint32_t)cpu_id);
		secondary_park();
	}
	part_stop_if_stopping(PARTITION_A_ID);
	hv_arch_set_cpu_state(HV_CPU_STATE_RUNNING);
	hv_arch_start_partition((uintptr_t)part_a_entry[index], 0UL,
				(uintptr_t)part_a_context[index]);
	__builtin_unreachable();
}

/* Start vCPU `index` at guest `entry` (an IPA) with `context` in x0, for
 * a PSCI CPU_ON that hv_psci_call_vcpus accepted. Returns 0 or a PSCI
 * error code. */
int hv_partition_start_vcpu(hv_u32 index, hv_u64 entry, hv_u64 context)
{
	extern void hv_printk(const char *fmt, ...);
	hv_u32 cpu;
	int rc;
	int ready;
	uint32_t why = 0U;
	unsigned tries;

	if (index == 0U || index >= HAVEN_PART_A_VCPUS)
		return HV_PSCI_INTERNAL_FAILURE;
	cpu = PART_A_CPU(index); /* static pinning */
	if (entry < PART_A_IPA_BASE || entry >= PART_A_IPA_BASE + PART_A_SIZE)
		return HV_PSCI_INVALID_ADDRESS;
	if (hv_arch_logical_mpidr(cpu) == HV_ARCH_NO_CPU) {
		hv_printk("HAVEN: no CPU %u in the CPU map - vCPU %u not "
			  "started\n",
			  (unsigned)cpu, (unsigned)index);
		return HV_PSCI_INTERNAL_FAILURE;
	}
	/* SMP3: the CPU may have been switched off after a CPU_OFF; its
	 * state word must say so before it is started again. */
	ready = hv_arch_cpu_prepare_start(cpu, PART_A_READY_US);
	if (ready < 0) {
		hv_printk("HAVEN: CPU %u failed its set-up earlier - vCPU %u "
			  "not started\n",
			  (unsigned)cpu, (unsigned)index);
		return HV_PSCI_INTERNAL_FAILURE;
	}
	if (!ready) {
		hv_printk("HAVEN: CPU %u is not off - vCPU %u not started\n",
			  (unsigned)cpu, (unsigned)index);
		return HV_PSCI_INTERNAL_FAILURE;
	}
	part_a_entry[index] = entry;
	part_a_context[index] = context;
	/* The firmware may still be switching it off: ALREADY_ON, retry. */
	for (tries = 0;; tries++) {
		rc = hv_arch_psci_cpu_on(hv_arch_logical_mpidr(cpu),
					 (uintptr_t)secondary_entry);
		if (rc != HV_PSCI_ALREADY_ON || tries >= PART_A_ON_RETRIES)
			break;
		hv_arch_delay_us(PART_A_ON_RETRY_US);
	}
	if (rc != 0) {
		hv_printk("HAVEN: PSCI CPU_ON failed for CPU %u - vCPU %u not "
			  "started\n",
			  (unsigned)cpu, (unsigned)index);
		return HV_PSCI_INTERNAL_FAILURE;
	}
	hv_arch_secondary_start(cpu, partition_a_secondary_cpu_init);
	ready = hv_arch_cpu_wait_ready(cpu, &why, PART_A_READY_US);
	if (ready < 0) {
		hv_printk("HAVEN: CPU %u failed its set-up (%s) - vCPU %u not "
			  "started\n",
			  (unsigned)cpu, fail_name(why), (unsigned)index);
		return HV_PSCI_INTERNAL_FAILURE;
	}
	if (!ready) {
		hv_printk("HAVEN: CPU %u not ready within %u ms - vCPU %u not "
			  "started\n",
			  (unsigned)cpu, (unsigned)(PART_A_READY_US / 1000U),
			  (unsigned)index);
		return HV_PSCI_INTERNAL_FAILURE;
	}
	hv_printk("HAVEN: CPU %u ready, partition A vCPU %u started at IPA "
		  "0x%lx\n",
		  (unsigned)cpu, (unsigned)index, (unsigned long)entry);
	return 0;
}

/* SMP3: the vCPU on `cpu` called CPU_OFF (its table entry is already OFF):
 * the CPU runs no partition from here and is switched off through the
 * firmware, so a later CPU_ON can start it again. Returns only if the
 * firmware refused. */
void hv_partition_vcpu_off(hv_u32 cpu)
{
	if (part_a_index(cpu) <= 0)
		return;
	/* the state first: a snapshot between the two must not see RUNNING
	 * with no partition */
	hv_arch_set_cpu_state(HV_CPU_STATE_GUEST_OFF);
	hv_arch_set_cpu_partition(cpu, 0U);
	hv_arch_cpu_off_self(cpu);
}

#else
/* One vCPU: as part_a_gicr without the lock (one CPU reaches the model);
 * an enable write delivers the SGIs kept pending while disabled. */
static int part_a_gicr(void *ctx, hv_u64 off, hv_u32 size, int write,
		       hv_u64 *val)
{
	int r = hv_vgic_gicr_access(ctx, off, size, write, val);

	if (write)
		hv_vgic_deliver_sgis(ctx, ctx, hv_vgic_sgi_take(ctx));
	return r;
}
#define PART_A_GICD hv_vgic_gicd_access
#define PART_A_GICR part_a_gicr
#endif

static void part_a_vgic_setup(void)
{
	extern void hv_printk(const char *fmt, ...);
	static const struct hv_vgic_hooks hooks = {part_a_owns,
						   part_a_hw_enable};
	hv_u64 mpidr;

	__asm__ volatile("mrs %0, vmpidr_el2" : "=r"(mpidr));
	hv_vgic_init(&part_a_vgic[0], 0U, mpidr, &hooks);
#if HAVEN_PART_A_VCPUS > 1
	/* vCPU c's redistributor frame follows vCPU c-1's (only the last
	 * reports GICR_TYPER.Last); the distributor model is vCPU 0's,
	 * shared by all. Hardware CPU: the one vCPU c is pinned to;
	 * affinity: its guest MPIDR, which GICR_TYPER reports. */
	part_a_peers[0] = &part_a_vgic[0];
	part_a_vcpus.mpidr[0] = mpidr;
	part_a_vcpus.state[0] = HV_VCPU_ON;
	for (hv_u32 c = 1U; c < HAVEN_PART_A_VCPUS; c++) {
		hv_vgic_init(&part_a_vgic[c], PART_A_CPU(c),
			     hv_arch_logical_mpidr(c), &hooks);
		part_a_vgic[c - 1U].last_frame = 0U;
		part_a_peers[c] = &part_a_vgic[c];
		part_a_vcpus.mpidr[c] = hv_arch_logical_mpidr(c);
		part_a_vcpus.state[c] = HV_VCPU_OFF;
	}
	hv_vgic_set_peers(part_a_peers, HAVEN_PART_A_VCPUS);
	part_a_vcpus.count = HAVEN_PART_A_VCPUS;
#endif
	for (hv_u32 c = 0; c < HAVEN_PART_A_VCPUS; c++) {
		if (hv_mmio_register(PART_A_CPU(c), PART_A_VGICD_IPA,
				     HV_VGIC_GICD_SIZE, PART_A_GICD,
				     &part_a_vgic[0]) != HV_OK)
			hv_panic("partition A GIC emulation setup failed");
		for (hv_u32 f = 0; f < HAVEN_PART_A_VCPUS; f++)
			if (hv_mmio_register(PART_A_CPU(c),
					     PART_A_VGICR_IPA +
						     f * HV_VGIC_GICR_SIZE,
					     HV_VGIC_GICR_SIZE, PART_A_GICR,
					     &part_a_vgic[f]) != HV_OK)
				hv_panic("partition A GIC emulation setup "
					 "failed");
	}
	hv_printk("HAVEN: partition A GICv3 emulated (GICD 0x%lx, GICR "
		  "0x%lx); owned interrupts wait for the guest\n",
		  (unsigned long)PART_A_VGICD_IPA,
		  (unsigned long)PART_A_VGICR_IPA);
#if HAVEN_PART_A_VCPUS > 1
	hv_printk("HAVEN: partition A has %u vCPUs\n",
		  (unsigned)HAVEN_PART_A_VCPUS);
	for (hv_u32 c = 1U; c < HAVEN_PART_A_VCPUS; c++)
		hv_printk("HAVEN: partition A vCPU %u on CPU %u waits for the "
			  "guest's PSCI CPU_ON\n",
			  (unsigned)c, (unsigned)PART_A_CPU(c));
#endif
}
#endif

#ifdef HAVEN_ARCH_ARM64 /* every partition, whatever A's vCPU count */
#define PART_STOP_US 100000U /* deadline for each of a partition's CPUs */
#define PART_MAX_ID 3U /* partition IDs 1 (A) and 2 (B) */

extern hv_u32 hv_arch_cpu_partition_copy(hv_u32 *out);
extern int hv_arch_stop_cpu(uint32_t cpu, uint64_t timeout_us);
extern void hv_arch_mark_stopped(uint32_t cpu);

/* Set once a partition stops; read by its CPUs still in set-up. */
static hv_u32 part_stopping[PART_MAX_ID];

#define PART_CPU_TEXT (3U * 32U + 1U) /* " 31" per CPU, and the NUL */

/* " 2 3": the CPUs of `mask` in ascending order, each after a space. */
static void part_cpu_list(hv_u32 mask, char buf[PART_CPU_TEXT])
{
	hv_u32 at = 0U;

	for (hv_u32 c = 0U; c < 32U; c++) {
		if ((mask & (1U << c)) == 0U)
			continue;
		buf[at++] = ' ';
		if (c >= 10U)
			buf[at++] = (char)('0' + c / 10U);
		buf[at++] = (char)('0' + c % 10U);
	}
	buf[at] = '\0';
}

/* The partition on `cpu` stops (SYSTEM_OFF, SYSTEM_RESET or a stage-2
 * abort): every other CPU HAVEN's partition table gives to it stops too,
 * before `cpu` parks (20261205-partition-stop). The "stopping" word goes
 * first, then the table copy: a CPU in set-up publishes its entry, then
 * reads the word (part_stop_if_stopping), so one of the two sees the
 * other. `cpu` marks itself stopped before it waits, so a peer stopping
 * the same partition at the same time does not wait for it. */
void hv_partition_stop_others(hv_u32 cpu)
{
	extern void hv_printk(const char *fmt, ...);
	hv_u32 table[32];
	hv_u32 n = hv_arch_cpu_partition_copy(table);
	hv_u32 peers;
	hv_u32 missed = 0U;

	if (cpu < n && table[cpu] != 0U && table[cpu] < PART_MAX_ID) {
		__atomic_store_n(&part_stopping[table[cpu]], 1U,
				 __ATOMIC_SEQ_CST);
		n = hv_arch_cpu_partition_copy(table);
	}
	peers = hv_partition_peers(table, n, cpu);
	hv_arch_mark_stopped(cpu);
	for (hv_u32 c = 0U; c < n; c++)
		if ((peers & (1U << c)) != 0U &&
		    !hv_arch_stop_cpu(c, PART_STOP_US)) {
			missed |= 1U << c;
			hv_printk("HAVEN: CPU %u did not stop within %u ms\n",
				  (unsigned)c,
				  (unsigned)(PART_STOP_US / 1000U));
		}
	/* One line for the whole stop (20261206-stop-log): the per-CPU lines
	 * may interleave with a guest's own UART output. */
	if (cpu < n && table[cpu] != 0U) {
		char on[PART_CPU_TEXT], off[PART_CPU_TEXT];

		part_cpu_list((peers & ~missed) | (1U << cpu), on);
		part_cpu_list(missed, off);
		hv_printk(
			"HAVEN: partition %u stopped on CPUs%s; did not stop:%s\n",
			(unsigned)table[cpu], on, missed != 0U ? off : " none");
	}
}

/* A CPU about to enter `partition` for the first time, its table entry
 * already published: if the partition is stopping, park instead. */
static void part_stop_if_stopping(hv_u32 partition)
{
	extern void hv_printk(const char *fmt, ...);
	extern uint32_t hv_arch_cpu_id(void);
	uint32_t cpu = hv_arch_cpu_id();

	if (partition >= PART_MAX_ID ||
	    __atomic_load_n(&part_stopping[partition], __ATOMIC_SEQ_CST) == 0U)
		return;
	/* The budget stays on, as on every other stop path: a stopped CPU
	 * looks the same to read-back whichever path stopped it. */
	hv_printk("HAVEN: partition stopping; CPU %u parked in set-up\n",
		  (unsigned)cpu);
	hv_arch_set_cpu_state(HV_CPU_STATE_STOPPED);
	hv_arch_mark_stopped(cpu);
	for (;;)
		__asm__ volatile("wfe");
}
#endif

/* -----------------------------------------------------------------------
 * partitions_launch - public API, called from haven_init()
 *
 * Steps:
 *   1. Map stage-2 memory regions for both partitions.
 *   2. Assign interrupt ownership.
 *   3. Program CPU time budgets.
 *   4. (ARM64 only) ERET into partition A.  hv_arch_start_partition()
 *      never returns; secondary CPUs are started by partition A later.
 *
 * On host builds the function returns after completing the policy steps
 * so that test binaries can validate the configuration without any
 * hardware interaction.
 * ----------------------------------------------------------------------- */

#if defined(PART_B_SIZE) && HAVEN_PART_B_VCPUS > 1
/* B's EL1 virtual timer PPI on the CPU of one of its vCPUs after the first. */
static void part_b_vtimer_assign(hv_u32 cpu)
{
	const struct hv_irq_route vtimer = {.irq_id = PART_B_VTIMER_PPI,
					    .owner_partition_id =
						    PARTITION_B_ID,
					    .target_cpu = cpu};

	if (hv_irq_assign(&vtimer) != HV_OK)
		hv_panic("partition B IRQ assignment failed");
}
#endif

#if defined(PART_B_SIZE) && defined(HAVEN_ARCH_ARM64)
/* Bring up one of partition B's CPUs via PSCI and point it at Haven's
 * secondary spin-loop. Once the mailbox is filled (hv_arch_secondary_start),
 * the CPU jumps to partition_b_secondary_cpu_init and ERETs into B.
 *
 * The PSCI CPU_ON call is asynchronous: the CPU may still be waking up
 * when we write the mailbox, so the SEV in hv_arch_secondary_start
 * guarantees the wake-up is observed. */
/* As partition A's start (C8): the firmware may still hold the CPU or
 * be switching it off, ALREADY_ON, retry. */
#define PART_B_ON_RETRIES 50U
#define PART_B_ON_RETRY_US 2000U

static int part_b_cpu_on(hv_u32 cpu)
{
	extern void hv_arch_delay_us(uint64_t us);
	int rc;

	for (unsigned tries = 0;; tries++) {
		rc = hv_arch_psci_cpu_on(hv_arch_logical_mpidr(cpu),
					 (uintptr_t)secondary_entry);
		if (rc != HV_PSCI_ALREADY_ON || tries >= PART_B_ON_RETRIES)
			return rc;
		hv_arch_delay_us(PART_B_ON_RETRY_US);
	}
}

static void part_b_start_cpu(hv_u32 cpu)
{
	extern void hv_printk(const char *fmt, ...);
	uint32_t why = 0U;
	int ready;

	if (hv_arch_logical_mpidr(cpu) == HV_ARCH_NO_CPU) {
		/* No MPIDR to switch on: never issue CPU_ON for an index the
		 * platform's CPU map does not contain (control L5). */
		hv_printk("HAVEN: no CPU %u in the CPU map - partition B not "
			  "started\n",
			  (unsigned)cpu);
	} else if (part_b_cpu_on(cpu) == 0) {
		hv_arch_secondary_start(cpu, partition_b_secondary_cpu_init);
		/* PSCI success only means the CPU was switched on; partition B
		 * runs there when the CPU reports its EL2 setup done (B3). */
		ready = hv_arch_cpu_wait_ready(cpu, &why, PART_B_READY_US);
		if (ready > 0)
			hv_printk("HAVEN: CPU %u ready, partition B started "
				  "(VMID=%u)\n",
				  (unsigned)cpu, PARTITION_B_ID);
		else if (ready < 0)
			hv_printk("HAVEN: CPU %u failed its set-up (%s) - "
				  "partition B not started\n",
				  (unsigned)cpu, fail_name(why));
		else
			hv_printk("HAVEN: CPU %u not ready within %u ms - "
				  "partition B not started\n",
				  (unsigned)cpu,
				  (unsigned)(PART_B_READY_US / 1000U));
	} else {
		hv_printk("HAVEN: PSCI CPU_ON failed for CPU %u - partition B "
			  "inactive\n",
			  (unsigned)cpu);
	}
}
#endif

void partitions_launch(void)
{
	hv_u32 i;
	hv_status_t st;
	hv_u64 part_a_arg;
	extern void hv_printk(const char *fmt, ...);

#ifdef PART_B_SIZE
	hv_printk("HAVEN: launching 2-partition configuration\n");
#else
	hv_printk("HAVEN: launching partition A\n");
#endif

	/* ----- Stage-2 memory mapping ------------------------------------- */

	st = hv_stage2_map_partition(&part_a_mem_cfg);
	if (st != HV_OK) {
		hv_panic("partition A stage-2 mapping failed");
	}
	hv_printk(
		"HAVEN: partition A mapped PA=0x%lx IPA=0x%lx size=%uMB + UART MMIO\n",
		(unsigned long)PART_A_PA_BASE, (unsigned long)PART_A_IPA_BASE,
		(unsigned)(PART_A_SIZE >> 20));

#ifdef PART_B_SIZE
	st = hv_stage2_map_partition(&part_b_mem_cfg);
	if (st != HV_OK) {
		hv_stage2_unmap_partition(PARTITION_A_ID);
		hv_panic("partition B stage-2 mapping failed");
	}
	hv_printk("HAVEN: partition B mapped PA=0x%lx IPA=0x%lx size=%uMB\n",
		  (unsigned long)PART_B_PA_BASE, (unsigned long)PART_B_IPA_BASE,
		  (unsigned)(PART_B_SIZE >> 20));
#ifdef HAVEN_GUEST_B_GPIO
	hv_printk("HAVEN: partition B owns the GPIO at PA=0x%lx\n",
		  (unsigned long)PART_B_GPIO_BASE);
#endif
#ifdef HAVEN_SHARED_PAGE
	hv_printk("HAVEN: shared page PA=0x%lx size=%uMB, B writes at IPA=0x%lx, "
		  "A reads at IPA=0x%lx\n",
		  (unsigned long)SHARED_PAGE_PA, (unsigned)(SHARED_PAGE_SIZE >> 20),
		  (unsigned long)SHARED_PAGE_B_IPA,
		  (unsigned long)SHARED_PAGE_A_IPA);
#endif
#else
	/* Owner decision (D5): no partition B until it has its own record. */
	hv_printk("HAVEN: partition B not started: no memory on this "
		  "platform\n");
#endif

	/* ----- DMA grants (after both partitions own their memory) -------- */

	part_a_arg = apply_dma_grants(PARTITION_A_ID);
#ifdef HAVEN_PART_A_DTB_IPA
	/* Linux guest: x0 carries the device tree's IPA (arm64 boot protocol). */
	part_a_arg = (uintptr_t)HAVEN_PART_A_DTB_IPA;
	hv_printk("HAVEN: partition A boots with device tree at IPA 0x%lx\n",
		  (unsigned long)part_a_arg);
#endif
	(void)part_a_arg; /* used on ARM64 only */

	/* ----- IRQ ownership ---------------------------------------------- */

	for (i = 0U; i < sizeof(part_a_irqs) / sizeof(part_a_irqs[0]); ++i) {
		st = hv_irq_assign(&part_a_irqs[i]);
		if (st != HV_OK) {
			hv_panic("partition A IRQ assignment failed");
		}
	}
#if defined(HAVEN_PART_A_DTB_IPA) && HAVEN_PART_A_VCPUS > 1
	/* vCPUs 1 to N-1: the virtual timer PPI on their CPUs, before the
	 * GIC models are set up (they disable what the partition owns). */
	for (i = 1U; i < HAVEN_PART_A_VCPUS; ++i) {
		const struct hv_irq_route vtimer = {
			.irq_id = 27U,
			.owner_partition_id = PARTITION_A_ID,
			.target_cpu = PART_A_CPU(i)};

		if (hv_irq_assign(&vtimer) != HV_OK)
			hv_panic("partition A IRQ assignment failed");
	}
#endif
#ifdef PART_A_UART_INTID
	hv_printk("HAVEN: partition A IRQs assigned (SPI " HV_STR(
		PART_A_UART_INTID) " -> CPU 0)\n");
#else
	hv_printk("HAVEN: partition A IRQs assigned (no UART)\n");
#endif
#if defined(HAVEN_PART_A_DTB_IPA) && defined(HAVEN_ARCH_ARM64)
	part_a_vgic_setup();
#endif

#ifdef PART_B_SIZE
	for (i = 0U; i < sizeof(part_b_irqs) / sizeof(part_b_irqs[0]); ++i) {
		st = hv_irq_assign(&part_b_irqs[i]);
		if (st != HV_OK) {
			hv_panic("partition B IRQ assignment failed");
		}
	}
#if HAVEN_PART_B_VCPUS > 1
	for (i = 1U; i < HAVEN_PART_B_VCPUS; ++i)
		part_b_vtimer_assign(PART_B_CPU_N(i));
#endif
	hv_printk("HAVEN: partition B IRQs assigned (PPI 27 on CPU 2)\n");
#ifdef PART_B_SPI_INTID
	if (hv_irq_assign(&part_b_spi) != HV_OK) {
		hv_panic("partition B IRQ assignment failed");
	}
	hv_printk("HAVEN: partition B SPI " HV_STR(
		PART_B_SPI_INTID) " -> CPU 2 (grant 2)\n");
#endif
#endif

	/* ----- Scheduler budgets ------------------------------------------ */

	st = hv_budget_set(&part_a_budget);
	if (st != HV_OK) {
		hv_panic("partition A budget setup failed");
	}
#ifndef PART_B_SIZE
	hv_printk("HAVEN: budget set  A=%ums/%ums\n",
		  (unsigned)(part_a_budget.budget_ns / 1000000U),
		  (unsigned)(part_a_budget.period_ns / 1000000U));
#else
#ifdef HAVEN_PART_B_BUDGET_OFF
	/* B owns its CPUs and runs unthrottled: the critical partition of the
	 * crash-containment scene (20261227-crash-containment). */
	hv_printk("HAVEN: budgets set  A=%ums/%ums  B=off\n",
		  (unsigned)(part_a_budget.budget_ns / 1000000U),
		  (unsigned)(part_a_budget.period_ns / 1000000U));
#else
	st = hv_budget_set(&part_b_budget);
	if (st != HV_OK) {
		hv_panic("partition B budget setup failed");
	}
	hv_printk("HAVEN: budgets set  A=%ums/%ums  B=%ums/%ums\n",
		  (unsigned)(part_a_budget.budget_ns / 1000000U),
		  (unsigned)(part_a_budget.period_ns / 1000000U),
		  (unsigned)(part_b_budget.budget_ns / 1000000U),
		  (unsigned)(part_b_budget.period_ns / 1000000U));
#endif
#endif

#ifdef HAVEN_ARCH_ARM64
	hv_printk("HAVEN: enabling stage-2 for partition A (VMID=%u)\n",
		  PARTITION_A_ID);
	hv_arch_stage2_enable(PARTITION_A_ID, PARTITION_A_ID);

#ifdef PART_B_SIZE
	/* Partition B's vCPUs, one CPU at a time (part_b_start_cpu). */
	for (i = 0U; i < HAVEN_PART_B_VCPUS; ++i)
		part_b_start_cpu(PART_B_CPU_N(i));
#endif /* PART_B_SIZE */

	hv_printk("HAVEN: ERET -> partition A entry IPA=0x%lx\n",
		  (unsigned long)PART_A_IPA_BASE);
	/* Fail closed: partition A does not run without its budget
	 * (20261201-ready-after-setup), and CPU 0 is A's only once it has
	 * one. */
	if (!hv_arch_budget_start(hv_arch_cpu_id(), part_a_budget.budget_ns,
				  part_a_budget.period_ns))
		hv_panic("partition A budget start failed");
	hv_arch_set_cpu_partition(hv_arch_cpu_id(), PARTITION_A_ID);
	hv_printk("HAVEN: CPU 0 budget enforced by the EL2 timer "
		  "(partition A)\n");
	hv_arch_set_cpu_state(HV_CPU_STATE_RUNNING);
	hv_arch_start_partition(
		(uintptr_t)PART_A_IPA_BASE,
		(uintptr_t)(PART_A_IPA_BASE + PART_A_SIZE - 0x1000UL),
		(uintptr_t)part_a_arg);

	/* Unreachable - ERET transfers control permanently */
#endif
}
