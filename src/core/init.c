/* SPDX-License-Identifier: Apache-2.0 */
/* Haven hypervisor main initialization sequence.
 *
 * haven_init() is called once by the primary CPU after the boot stub
 * (arch/arm64/boot.S) has zeroed BSS and set up the stack.
 *
 * Order of initialization matters:
 *   1. Architecture layer (exception vectors, CPU registers)
 *   2. Platform layer (UART for early output, timer frequency)
 *   3. Isolation policy modules (stage2, irq, budget, smmu, iommu, timer, el2)
 *   4. Partition launch
 */

#include <haven/budget_sched.h>
#include <haven/cpu_state.h>
#include <haven/el2_exceptions.h>
#include <haven/iommu.h>
#include <haven/irq_ownership.h>
#include <haven/platform.h>
#include <haven/smmu.h>
#include <haven/stage2.h>
#include <haven/timer.h>
#include <haven/types.h>
#include <stdint.h>

#ifdef HAVEN_ARCH_ARM64
#include <asm/gic.h>
#include "drivers/iommu/smmu_v3.h"
#include "drivers/irqchip/gic_v3.h"
extern uint64_t hv_arch_logical_mpidr(uint32_t cpu);
#endif

/* Forward declarations for platform and arch layers */
extern void platform_init(void);
extern void hv_arch_cpu_init(void);
extern void hv_arch_timer_init(void);
extern void partitions_launch(void);

/* Forward declarations defined later in this file */
static void hv_print_banner(void);

/* Set by CMakeLists.txt for the haven image; other builds of this file
 * (host tests) say so */
#ifndef HAVEN_VERSION_STRING
#define HAVEN_VERSION_STRING "unknown"
#endif
#ifndef HAVEN_BUILD_COMMIT
#define HAVEN_BUILD_COMMIT "unknown"
#endif
#ifndef HAVEN_BUILD_OPTIONS
#define HAVEN_BUILD_OPTIONS "unknown"
#endif
static void hv_check_hardware_features(void);

/* -----------------------------------------------------------------------
 * haven_init - hypervisor entry point (called from boot.S)
 *
 * dtb_pa: physical address of the device tree blob passed by firmware.
 *         Used to discover memory map and partition configuration.
 * ----------------------------------------------------------------------- */
void haven_init(uintptr_t dtb_pa)
{
	/* Step 1: ARM64 architecture layer
   * Programs HCR_EL2, VTCR_EL2, SCTLR_EL2, VTTBR_EL2=0,
   * installs exception vectors, enables GICv3 system registers. */
	hv_arch_cpu_init();

	/* Step 2: Platform layer
   * Initializes early UART (for hv_printk), reads GIC/SMMU base
   * addresses, and programs the generic timer frequency. */
	platform_init();

	/* Print banner now that UART is available */
	hv_print_banner();

#ifdef HAVEN_ARCH_ARM64
	/* FINDINGS B3: logical CPU 0 is entry 0 of the platform CPU map; the
	 * boot CPU uses stack slot 0, so it must be that entry. */
	{
		extern uint32_t hv_arch_cpu_id(void);
		extern void hv_panic(const char *msg);
		extern void hv_arch_set_cpu_state(hv_u32 state);

		hv_arch_set_cpu_state(HV_CPU_STATE_SETUP); /* cpu_state.h */

		if (hv_arch_cpu_id() != 0U)
			hv_panic("boot CPU is not entry 0 of the CPU map");
	}
	/* FINDINGS A1 (option A): Haven's own EL2 identity map, before any
	 * stage-2 or SMMU structure is written. */
	{
		extern int hv_arch_el2_mmu_build(void);
		extern void hv_arch_el2_mmu_enable(void);
		extern void hv_panic(const char *msg);
		extern volatile uint64_t hv_el2_ttbr;
		extern void hv_printk(const char *fmt, ...);
		int rc = hv_arch_el2_mmu_build();

		if (rc != 0) {
			hv_printk("HAVEN: EL2 map rejected (rc=%d)\n", rc);
			hv_panic("EL2 stage-1 map invalid");
		}
		hv_arch_el2_mmu_enable();
		if (hv_el2_ttbr != 0U)
			hv_printk("HAVEN: EL2 stage-1 on (identity map, "
				  "image Normal WB, MMIO Device)\n");
		else
			hv_printk("HAVEN: EL2 stage-1 off (no EL2 map on this "
				  "platform)\n");
	}
#endif

	/* Step 3: Verify hardware supports all required features */
	hv_check_hardware_features();

	/* Step 4: EL2 physical timer
   * Enables CNTHP_CTL_EL2 with IMASK set (no interrupt until deadline). */
	hv_arch_timer_init();

#ifdef HAVEN_ARCH_ARM64
	if (gic_v3_init((uintptr_t)platform->gic_dist_base(),
			(uintptr_t)platform->gic_redist_base(),
			platform->nr_cpus()) != HV_OK) {
		extern void hv_panic(const char *msg);
		hv_panic("GICv3 initialization failed");
	}

	if (smmu_v3_init((uintptr_t)platform->smmu_base(), 256U) != HV_OK) {
		extern void hv_panic(const char *msg);
		hv_panic("SMMUv3 initialization failed");
	}
#endif

	/* Step 5: Isolation policy modules
   * These are the core haven subsystems.  All operate on static state
   * (no heap).  Initialization order does not matter between them,
   * but all must complete before partitions are launched. */
	hv_stage2_init();
	hv_irq_owner_init();
	hv_budget_sched_init();
	hv_smmu_init();
	hv_iommu_init();
	hv_timer_init();
	hv_el2_exceptions_init();

#ifdef HAVEN_ARCH_ARM64
	/* Physical interrupts at EL2 on the boot CPU: Haven's own (the SMMU
	 * event queue) and those it injects into partitions.  If the platform
	 * names no SMMU interrupt or the SMMU has no event queue, events stay
	 * in memory for external read-back. */
	{
		extern void hv_arch_phys_irq_init(uint32_t smmu_intid);
		uint32_t irq = (platform->smmu_evtq_irq != NULL) ?
				       platform->smmu_evtq_irq() :
				       0U;

		if (irq != 0U && (smmu_v3_enable_event_irq() != HV_OK ||
				  gic_v3_configure_irq(irq, GIC_PRIO_HYPERVISOR,
						       1) != HV_OK ||
				  /* the boot CPU's MPIDR, not MPIDR 0: on
				   * cix-p1 MPIDR 0 is logical CPU 1 (C5) */
				  gic_v3_route_irq(irq, hv_arch_logical_mpidr(
								 0U)) != HV_OK ||
				  gic_v3_enable_irq(irq) != HV_OK)) {
			irq = 0U;
		}
		hv_arch_phys_irq_init(irq);
	}
#endif

	/* Step 6: Load partition configuration from DTB or built-in table.
   * For Phase 1, a minimal built-in config is used (no DTB parsing). */
	(void)dtb_pa; /* DTB parsing added in Phase 2/3 */

	/* Step 7: Launch partitions
   * Programs stage-2 tables, assigns IRQs and budgets, then
   * performs ERET to each partition's entry point. */
	partitions_launch();

	/* Idle loop - primary CPU waits for timer/IRQ events */
	while (1) {
		__asm__ volatile("wfi" : : : "memory");
	}
}

/* -----------------------------------------------------------------------
 * hv_print_banner - log the version, commit and options to early UART.
 * ----------------------------------------------------------------------- */
static void hv_print_banner(void)
{
	/* hv_printk is defined in src/common/printk.c */
	extern void hv_printk(const char *fmt, ...);
	hv_printk("Haven hypervisor starting\n");
	hv_printk("  Version: " HAVEN_VERSION_STRING "\n");
	/* HEAD when CMake configured, and the layout options
	 * (20261219-build-identity, HT-07): a serial log names its kit */
	hv_printk("  Commit:  " HAVEN_BUILD_COMMIT "\n");
	hv_printk("  Options: " HAVEN_BUILD_OPTIONS "\n");
	/* the commit's time (SOURCE_DATE_EPOCH, cmake/reproducible.cmake) */
	hv_printk("  Build:   " __DATE__ " " __TIME__ "\n");
}

/* -----------------------------------------------------------------------
 * hv_check_hardware_features - verify required ARM64 features are present.
 *
 * Reads ID_AA64MMFR0_EL1 to confirm stage-2 page tables are supported.
 * Reads ID_AA64PFR0_EL1 to confirm GICv3 system registers are available.
 * Halts with a fatal message if any required feature is absent.
 * ----------------------------------------------------------------------- */
static void hv_check_hardware_features(void)
{
	extern void hv_printk(const char *fmt, ...);
	extern void hv_panic(const char *msg);

	/* ID_AA64MMFR0_EL1 bits [3:0]: VMSAv8-64 stage-2 support.
   * Value >= 1 means stage-2 is supported. */
	uint64_t mmfr0 = 0;
	__asm__ volatile("mrs %0, id_aa64mmfr0_el1" : "=r"(mmfr0));
	uint32_t parange = (uint32_t)(mmfr0 & 0xf);
	if (parange == 0) {
		hv_panic("CPU does not support stage-2 MMU");
	}

	/* ID_AA64PFR0_EL1 bits [27:24]: GIC CPU interface version.
   * 0b0001 = GICv3/v4 system registers supported. */
	uint64_t pfr0 = 0;
	__asm__ volatile("mrs %0, id_aa64pfr0_el1" : "=r"(pfr0));
	uint32_t gic = (uint32_t)((pfr0 >> 24) & 0xf);
	if (gic == 0) {
		hv_panic("CPU does not support GICv3 system registers");
	}

	hv_printk("  CPU: PARange=%u GIC=v3 - features OK\n", parange);
}
