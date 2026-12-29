/* SPDX-License-Identifier: Apache-2.0 */
/*
 * tests/demos/guest_b_cluster.c - partition B as an "instrument cluster":
 * a 1 kHz control loop that never ends (APPLICATION-DIRECTION W1).
 *
 * Built only with -DHAVEN_GUEST_B_CLUSTER=ON (GUEST_B_CLUSTER). After the
 * timer test of guest_b_timer.c, vCPU 0 of partition B runs this loop: the
 * EL1 virtual timer (CNTV, PPI 27) fires on absolute deadlines one period
 * apart (CNTV_CVAL_EL0 += period, so lateness does not accumulate), and
 * each interrupt is one control period. Between periods the vCPU waits in
 * WFI. The loop has no exit: it is what must keep running when partition A
 * (Linux) crashes (docs/methodology/stage2/20261227-crash-containment).
 *
 * Partition B has no UART, so the loop reports through guest_b_cluster in
 * its own RAM, read by the host over QMP like guest_b_status:
 *   ticks        periods handled (each a timer interrupt)
 *   misses       whole periods skipped: a period whose interrupt came more
 *                than one period late counts the periods it missed
 *   late_*       delay from the programmed deadline to the handler
 *   beat         the heartbeat a LED would show: ticks / 500, so it
 *                toggles at 1 Hz (W3 puts it on a GPIO pin)
 *   misses_sat   1 once misses has saturated at 0xffffffff (it then stays
 *                there); 0 otherwise (20261229-a5-haven, H5-11)
 * With GUEST_SHARED_PAGE each period also publishes ticks, misses, beat and
 * a gauge value in the shared page (guest_shared.h), which partition A reads.
 * In QEMU the timing is the host's, not the board's: the record shows that
 * the loop runs and roughly how often, not real-time behaviour.
 *
 * Timer registers: Arm ARM D24 (CNTV_CTL_EL0 ENABLE bit 0, CNTV_CVAL_EL0).
 */

#include <stdint.h>

#include "guest_cluster_time.h"

#ifdef GUEST_SHARED_PAGE
#include "guest_shared.h"
#endif


#define CLUSTER_MAGIC 0x48564e43U /* "HVNC" */
#define CLUSTER_HZ 1000U
#define BEAT_TICKS 500U

/* Layout read by the host (run_crash.py): 13 32-bit words. */
struct guest_b_cluster {
	uint32_t magic;
	uint32_t state; /* 1 running */
	uint32_t ticks;
	uint32_t misses;
	uint32_t late_max_ns;
	uint32_t late_hist[5]; /* < 10 us, < 100 us, < 1 ms, < 10 ms, more */
	uint32_t period_ns;
	uint32_t beat;
	uint32_t misses_sat; /* 1: misses saturated (was pad, always 0) */
};

volatile struct guest_b_cluster guest_b_cluster
	__attribute__((section(".data"), used)) = {0};

static volatile uint32_t cluster_active;
static uint64_t cluster_period;
static uint64_t cluster_freq;
static uint64_t cluster_cval;

static uint32_t this_vcpu(void)
{
	uint64_t mpidr;

	__asm__ volatile("mrs %0, mpidr_el1" : "=r"(mpidr));
	return (uint32_t)(mpidr & 0xffU);
}

#ifdef GUEST_SHARED_PAGE

/* Publish B's state in the shared page (sequence lock, one writer). */
static void publish(volatile struct guest_b_cluster *c)
{
	volatile struct guest_shared *sh =
		(volatile struct guest_shared *)SHARED_B_IPA;
	uint32_t t = (c->ticks / 100U) % 240U; /* 0.1 s steps, 24 s cycle */

	sh->seq++;
	__asm__ volatile("dmb ishst" ::: "memory");
	sh->ticks = c->ticks;
	sh->misses = c->misses;
	sh->beat = c->beat;
	sh->speed_kmh = t <= 120U ? t : 240U - t;
	sh->magic = SHARED_MAGIC;
	__asm__ volatile("dmb ishst" ::: "memory");
	sh->seq++;
#ifdef GUEST_SHARED_CLEAN
	/* For a reader whose mapping of the page is not cacheable (Linux's
	 * /dev/mem on the board, 20261229-linux-hmi): clean the record's
	 * line to the point of coherency after each update. The record is
	 * 24 bytes at the start of the page, inside one cache line. QEMU
	 * does not model caches, so there this only costs the instruction. */
	__asm__ volatile("dc cvac, %0\n\tdsb ish" ::"r"(sh) : "memory");
#endif
}

/* Start the sequence lock from an even value: nothing else initialises
 * the shared page, and an odd start would invert the lock for every
 * reader (20261229-a5-haven, H5-9). B is the only writer. */
static void publish_init(void)
{
	volatile struct guest_shared *sh =
		(volatile struct guest_shared *)SHARED_B_IPA;

	sh->magic = 0U;
	sh->seq = 0U;
	__asm__ volatile("dmb ishst" ::: "memory");
}
#endif

#ifdef GUEST_B_GPIO
/* QEMU virt's PL061 (ARM DDI 0190): GPIODATA is addressed through a mask in
 * address bits [9:2], so a write to base + (mask << 2) changes only the
 * masked pins; GPIODIR at 0x400 (1 = output). Pin 0 toggles every period
 * (a 500 Hz square wave for a 1 kHz loop), pin 1 shows the heartbeat. */
#define GPIO_BASE 0x09030000UL
#define GPIO_DIR (GPIO_BASE + 0x400UL)
#define GPIO_PINS 0x3U
#define GPIO_DATA_PINS (GPIO_BASE + 0xCUL) /* mask 0x3 << 2 */

static void gpio_init(void)
{
	*(volatile uint32_t *)GPIO_DIR = GPIO_PINS;
	*(volatile uint32_t *)GPIO_DATA_PINS = 0U;
}

static void gpio_period(uint32_t ticks, uint32_t beat)
{
	*(volatile uint32_t *)GPIO_DATA_PINS = (ticks & 1U) | ((beat & 1U) * 2U);
}
#endif

/* Called from guest_irq_handler for the virtual timer; returns 1 when the
 * interrupt was a control period of this loop (the caller then only EOIs). */
int guest_b_cluster_tick(void)
{
	volatile struct guest_b_cluster *c = &guest_b_cluster;
	uint64_t now, late, ns, skipped;
	uint32_t sat;

	if (!cluster_active || this_vcpu() != 0U)
		return 0;
	__asm__ volatile("isb\n\tmrs %0, cntvct_el0" : "=r"(now));
	late = now > cluster_cval ? now - cluster_cval : 0U;
	ns = cluster_ticks_to_ns(late, cluster_freq); /* no overflow (H5-11) */
	c->ticks++;
	if (ns > c->late_max_ns)
		c->late_max_ns =
			(uint32_t)(ns > 0xffffffffULL ? 0xffffffffULL : ns);
	c->late_hist[ns < 10000U    ? 0 :
		     ns < 100000U   ? 1 :
		     ns < 1000000U  ? 2 :
		     ns < 10000000U ? 3 :
				      4]++;
	skipped = late / cluster_period;
	/* Every skipped period counts; misses saturates instead of wrapping,
	 * and misses_sat records that it did (H5-11). */
	sat = c->misses_sat;
	c->misses = cluster_add_misses(c->misses, skipped, &sat);
	c->misses_sat = sat;
	c->beat = c->ticks / BEAT_TICKS;
#ifdef GUEST_B_GPIO
	gpio_period(c->ticks, c->beat);
#endif
#ifdef GUEST_SHARED_PAGE
	publish(c);
#endif
	cluster_cval += cluster_period * (skipped + 1U);
	__asm__ volatile("msr cntv_cval_el0, %0\n\tisb" ::"r"(cluster_cval));
	return 1;
}

/* vCPU 0 only; the other vCPUs of B return and halt as before. */
void guest_b_cluster_run(void)
{
	volatile struct guest_b_cluster *c = &guest_b_cluster;
	uint64_t now;

	if (this_vcpu() != 0U)
		return;
	__asm__ volatile("mrs %0, cntfrq_el0" : "=r"(cluster_freq));
	cluster_period = cluster_freq / CLUSTER_HZ;
	if (cluster_period == 0U)
		cluster_period = 1U;
	c->period_ns = 1000000000U / CLUSTER_HZ;
	c->magic = CLUSTER_MAGIC;
	c->state = 1U;
#ifdef GUEST_B_GPIO
	gpio_init();
#endif
#ifdef GUEST_SHARED_PAGE
	publish_init();
#endif
	__asm__ volatile("isb\n\tmrs %0, cntvct_el0" : "=r"(now));
	cluster_cval = now + cluster_period;
	__asm__ volatile("msr cntv_cval_el0, %0" ::"r"(cluster_cval));
	__asm__ volatile("msr cntv_ctl_el0, %0\n\tisb" ::"r"(1UL));
	cluster_active = 1U;
	__asm__ volatile("msr daifclr, #2" ::: "memory");
	for (;;)
		__asm__ volatile("wfi");
}
