/* SPDX-License-Identifier: Apache-2.0 */
/*
 * drivers/irqchip/gic_v3.c - GICv3 interrupt controller driver.
 *
 * Programs the ARM GICv3 GICD (Distributor) and GICR (Redistributor) MMIO
 * registers to implement IRQ ownership isolation between Haven partitions.
 *
 * Design:
 *   - The hypervisor owns Distributor configuration at EL2.
 *   - Each SPI (IRQ ≥ 32) is affinity-routed to exactly one physical CPU.
 *   - IRQ ownership revocation disables the IRQ in GICD and clears its
 *     affinity routing - the IRQ cannot fire until explicitly reassigned.
 *   - PPIs (IRQ 16-31) are per-CPU and managed through GICR_SGI_OFFSET frame.
 *   - SGIs (IRQ 0-15) are always available to all CPUs; Haven does not
 *     restrict SGIs between partitions.
 *
 * References:
 *   ARM IHI 0069H - GIC Architecture Specification v3 and v4
 */

#include <asm/gic.h>
#include <haven/gicr_frames.h>
#include <haven/types.h>
#include <stdint.h>

/* -----------------------------------------------------------------------
 * Driver state
 * ----------------------------------------------------------------------- */

static struct {
	uintptr_t gicd_base;
	uintptr_t gicr_base;
	uint32_t nr_cpus;
	uint32_t nr_irqs;
	int initialized;
} gic;

/* What HAVEN last wrote to each CPU's PPI enables and priorities, replayed
 * by gic_v3_cpu_online: firmware's PSCI CPU_ON may reset the redistributor
 * of the CPU it starts (TF-A does), after the boot CPU programmed it
 * (docs/methodology/stage2/20261122-firmware-redistributor/, Amendment 1).
 * Zero at boot: gic_v3_init runs once. */
static struct {
	uint32_t enabled; /* PPI bits 16 to 31 HAVEN enabled */
	uint32_t prio_set; /* PPI bits whose priority HAVEN set */
	uint8_t prio[32];
} ppi_shadow[16];

/* -----------------------------------------------------------------------
 * Redistributor per-CPU base address
 * ----------------------------------------------------------------------- */

/* Each logical CPU's RD_base, found by GICR_TYPER affinity at init (D2,
 * ledger row 25): not logical index x a fixed stride, which is wrong when
 * frames are 256 KiB (GICv4) or the boot CPU is not core 0. 0: none. */
static uintptr_t gicr_frame[16];

static inline uintptr_t gicr_cpu_base(uint32_t cpu)
{
	return cpu < 16U ? gicr_frame[cpu] : 0U;
}

/* -----------------------------------------------------------------------
 * GICD Distributor initialization
 * ----------------------------------------------------------------------- */

static void gicd_init(void)
{
	uint32_t typer, itlines;

	/* Disable distributor while configuring */
	gic_write32(gic.gicd_base, GICD_CTLR, 0);
	gicd_wait_rwp(gic.gicd_base);

	/* Detect actual IRQ count from TYPER */
	typer = gic_read32(gic.gicd_base, GICD_TYPER);
	itlines = (typer & GICD_TYPER_ITLINES_MASK) >> GICD_TYPER_ITLINES_SHIFT;
	gic.nr_irqs = (itlines + 1) * 32;
	if (gic.nr_irqs > 1020)
		gic.nr_irqs = 1020;

	/* Put all SPIs in Group 1 Non-Secure */
	for (uint32_t i = 1; i < (gic.nr_irqs / 32); i++)
		gic_write32(gic.gicd_base, GICD_IGROUPR(i), 0xffffffff);

	/* Disable, clear pending/active for all SPIs */
	for (uint32_t i = 1; i < (gic.nr_irqs / 32); i++) {
		gic_write32(gic.gicd_base, GICD_ICENABLER(i), 0xffffffff);
		gic_write32(gic.gicd_base, GICD_ICPENDR(i), 0xffffffff);
		gic_write32(gic.gicd_base, GICD_ICACTIVER(i), 0xffffffff);
	}

	/* Default priority: Linux-level for all SPIs */
	for (uint32_t i = 8; i < (gic.nr_irqs / 4); i++)
		gic_write32(gic.gicd_base, GICD_IPRIORITYR(i),
			    GIC_PRIO_LINUX * 0x01010101U);

	/* Route all SPIs as 1-of-N until explicitly assigned */
	for (uint32_t i = GIC_SPI_BASE; i < gic.nr_irqs; i++)
		gic_write64(gic.gicd_base, GICD_IROUTER(i), GICD_IROUTER_IRM);

	/* Enable affinity routing and Group 1 (Non-secure layout, as Linux
	 * gic_dist_init: disabled with 0 above, then ARE_NS | G1A | G1). */
	gic_write32(gic.gicd_base, GICD_CTLR,
		    GICD_CTLR_ARE_NS | GICD_CTLR_ENABLE_G1A |
			    GICD_CTLR_ENABLE_G1);
	gicd_wait_rwp(gic.gicd_base);
}

/* -----------------------------------------------------------------------
 * GICR Redistributor initialization (per CPU)
 * ----------------------------------------------------------------------- */

/* A redistributor that does not wake within this time is left alone
 * (20261217-el2-core-fixes C4): the boot CPU wakes every CPU's
 * redistributor, also those of cores still off under the firmware. */
#define GICR_WAKE_LIMIT_US 100000U
#define GICR_WAKE_STEP_US 10U

static void gicr_cpu_init(uint32_t cpu)
{
	extern void hv_arch_delay_us(uint64_t us);
	extern void hv_printk(const char *fmt, ...);
	uintptr_t base = gicr_cpu_base(cpu);
	uint32_t waker;
	uint32_t waited = 0U;

	/* Wake the redistributor: clear ProcessorSleep */
	waker = gic_read32(base, GICR_WAKER);
	waker &= ~GICR_WAKER_PROCESSOR_SLEEP;
	gic_write32(base, GICR_WAKER, waker);

	/* Wait for ChildrenAsleep to clear, for a bounded time */
	while (gic_read32(base, GICR_WAKER) & GICR_WAKER_CHILDREN_ASLEEP) {
		if (waited >= GICR_WAKE_LIMIT_US) {
			hv_printk("HAVEN: redistributor of CPU %u did not wake "
				  "within %u ms; its SGIs and PPIs are not set "
				  "up\n",
				  (unsigned)cpu,
				  (unsigned)(GICR_WAKE_LIMIT_US / 1000U));
			return;
		}
		hv_arch_delay_us(GICR_WAKE_STEP_US);
		waited += GICR_WAKE_STEP_US;
	}

	/* All SGIs/PPIs → Group 1 NS */
	gic_write32(base, GICR_IGROUPR0, 0xffffffff);

	/* None active: a CPU that went off without handing an interrupt back
	 * would otherwise lose that PPI for good (HC-06), as the SPIs are
	 * made inactive at the distributor at boot */
	gic_write32(base, GICR_ICACTIVER0, 0xffffffffU);

	/* SGIs enabled by default; PPIs disabled (assigned per partition) */
	gic_write32(base, GICR_ICENABLER0, 0xffff0000U);
	gic_write32(base, GICR_ISENABLER0, 0x0000ffffU);

	/* Default priority: Linux-level */
	for (uint32_t i = 0; i < 8; i++)
		gic_write32(base, GICR_IPRIORITYR(i),
			    GIC_PRIO_LINUX * 0x01010101U);

	gicr_wait_rwp(base);
}

/* -----------------------------------------------------------------------
 * Public API
 * ----------------------------------------------------------------------- */

hv_status_t gic_v3_init(uintptr_t gicd_pa, uintptr_t gicr_pa, uint32_t nr_cpus)
{
	if (!gicd_pa || !gicr_pa || nr_cpus == 0 || nr_cpus > 16)
		return HV_EINVAL;

	gic.gicd_base = gicd_pa;
	gic.gicr_base = gicr_pa;
	gic.nr_cpus = nr_cpus;
	gic.initialized = 0;

	gicd_init();
	{
		extern uint64_t hv_arch_logical_mpidr(uint32_t cpu);
		extern void hv_printk(const char *fmt, ...);
		hv_u64 mpidr[16];
		hv_u32 found;

		for (uint32_t i = 0; i < nr_cpus; i++)
			mpidr[i] = hv_arch_logical_mpidr(i);
		found = hv_gicr_find_frames(gicr_pa, mpidr, nr_cpus,
					    gicr_frame);
		if (found != nr_cpus)
			hv_printk(
				"HAVEN: GIC redistributors found for %u of %u "
				"CPUs; the others get no PPIs\n",
				(unsigned)found, (unsigned)nr_cpus);
	}
	for (uint32_t i = 0; i < nr_cpus; i++)
		if (gicr_frame[i] != 0U)
			gicr_cpu_init(i);

	gic.initialized = 1;
	return HV_OK;
}

hv_status_t gic_v3_configure_irq(uint32_t irq, uint8_t priority, int edge)
{
	uint32_t reg, shift, val;

	if (!gic.initialized || irq < GIC_SPI_BASE || irq >= gic.nr_irqs)
		return HV_EINVAL;

	/* Priority: 1 byte per IRQ */
	reg = GICD_IPRIORITYR(irq / 4);
	shift = (irq % 4) * 8;
	val = gic_read32(gic.gicd_base, reg);
	val &= ~(0xffU << shift);
	val |= ((uint32_t)priority << shift);
	gic_write32(gic.gicd_base, reg, val);

	/* Edge/level: 2 bits per IRQ */
	reg = GICD_ICFGR(irq / 16);
	shift = (irq % 16) * 2;
	val = gic_read32(gic.gicd_base, reg);
	if (edge)
		val |= (2U << shift);
	else
		val &= ~(2U << shift);
	gic_write32(gic.gicd_base, reg, val);

	return HV_OK;
}

/* SPIs only.  A PPI is private to one CPU's redistributor, so it goes
 * through gic_v3_enable_ppi(cpu, irq); enabling it here used to reach CPU 0
 * whatever CPU owned it. */
hv_status_t gic_v3_enable_irq(uint32_t irq)
{
	if (!gic.initialized || irq < GIC_SPI_BASE || irq >= gic.nr_irqs)
		return HV_EINVAL;

	gic_write32(gic.gicd_base, GICD_ISENABLER(irq / 32), 1U << (irq % 32));
	return HV_OK;
}

hv_status_t gic_v3_disable_irq(uint32_t irq)
{
	if (!gic.initialized || irq < GIC_SPI_BASE || irq >= gic.nr_irqs)
		return HV_EINVAL;

	gic_write32(gic.gicd_base, GICD_ICENABLER(irq / 32), 1U << (irq % 32));
	gicd_wait_rwp(gic.gicd_base);
	return HV_OK;
}

static int ppi_valid(uint32_t cpu, uint32_t irq)
{
	return gic.initialized && cpu < gic.nr_cpus &&
	       gicr_cpu_base(cpu) != 0U && irq >= GIC_PPI_BASE &&
	       irq < GIC_SPI_BASE;
}

hv_status_t gic_v3_enable_ppi(uint32_t cpu, uint32_t irq)
{
	if (!ppi_valid(cpu, irq))
		return HV_EINVAL;

	gic_write32(gicr_cpu_base(cpu), GICR_ISENABLER0, 1U << irq);
	ppi_shadow[cpu].enabled |= 1U << irq;
	return HV_OK;
}

hv_status_t gic_v3_cpu_online(uint32_t cpu)
{
	uint32_t enabled;

	if (!gic.initialized || cpu >= gic.nr_cpus || gicr_cpu_base(cpu) == 0U)
		return HV_EINVAL;

	gicr_cpu_init(cpu);
	for (uint32_t irq = GIC_PPI_BASE; irq < GIC_SPI_BASE; irq++)
		if (ppi_shadow[cpu].prio_set & (1U << irq)) {
			uint32_t reg = GICR_IPRIORITYR(irq / 4U);
			uint32_t shift = (irq % 4U) * 8U;
			uint32_t val = gic_read32(gicr_cpu_base(cpu), reg);

			val &= ~(0xffU << shift);
			val |= (uint32_t)ppi_shadow[cpu].prio[irq] << shift;
			gic_write32(gicr_cpu_base(cpu), reg, val);
		}
	enabled = ppi_shadow[cpu].enabled;
	if (enabled != 0U)
		gic_write32(gicr_cpu_base(cpu), GICR_ISENABLER0, enabled);
	return HV_OK;
}

hv_status_t gic_v3_set_ppi_priority(uint32_t cpu, uint32_t irq,
				    uint8_t priority)
{
	uint32_t reg, shift, val;

	if (!ppi_valid(cpu, irq))
		return HV_EINVAL;

	reg = GICR_IPRIORITYR(irq / 4U);
	shift = (irq % 4U) * 8U;
	val = gic_read32(gicr_cpu_base(cpu), reg);
	val &= ~(0xffU << shift);
	val |= (uint32_t)priority << shift;
	gic_write32(gicr_cpu_base(cpu), reg, val);
	ppi_shadow[cpu].prio_set |= 1U << irq;
	ppi_shadow[cpu].prio[irq] = priority;
	return HV_OK;
}

hv_status_t gic_v3_disable_ppi(uint32_t cpu, uint32_t irq)
{
	if (!ppi_valid(cpu, irq))
		return HV_EINVAL;

	gic_write32(gicr_cpu_base(cpu), GICR_ICENABLER0, 1U << irq);
	gicr_wait_rwp(gicr_cpu_base(cpu));
	ppi_shadow[cpu].enabled &= ~(1U << irq);
	return HV_OK;
}

hv_status_t gic_v3_route_irq(uint32_t irq, uint64_t mpidr)
{
	if (!gic.initialized || irq < GIC_SPI_BASE || irq >= gic.nr_irqs)
		return HV_EINVAL;

	gic_write64(gic.gicd_base, GICD_IROUTER(irq),
		    gicd_irouter_from_mpidr(mpidr));
	return HV_OK;
}

uint32_t gic_v3_ack_irq(void)
{
	uint32_t iar;
	__asm__ volatile("mrs %0, icc_iar1_el1" : "=r"(iar));
	return iar;
}

void gic_v3_eoi_irq(uint32_t iar)
{
	__asm__ volatile("msr icc_eoir1_el1, %0" ::"r"((uint64_t)iar));
	__asm__ volatile("isb");
}

uint32_t gic_v3_nr_irqs(void)
{
	return gic.initialized ? gic.nr_irqs : 0;
}
