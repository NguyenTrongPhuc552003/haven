/* SPDX-License-Identifier: Apache-2.0 */
/* Hypervisor panic handler - logs message and halts the calling CPU. */

#include <haven/cpu_state.h>
#include <stdint.h>

extern void hv_printk(const char *fmt, ...);
/* The calling CPU's state (cpu_state.h); absent from host builds. */
extern void hv_arch_set_cpu_state(uint32_t state) __attribute__((weak));

/* -----------------------------------------------------------------------
 * hv_panic - print msg and halt the current CPU.
 *
 * Other CPUs keep running: nothing stops them (seen in
 * docs/methodology/stage2/20261201-ready-after-setup/, row R6). Halting
 * them would need an SGI to each.
 * ----------------------------------------------------------------------- */
void __attribute__((noreturn)) hv_panic(const char *msg)
{
	/* Disable IRQ and FIQ on this CPU to prevent re-entry */
	__asm__ volatile("msr daifset, #0xf" : : : "memory");
	if (hv_arch_set_cpu_state != 0)
		hv_arch_set_cpu_state(HV_CPU_STATE_HALTED);

	hv_printk("\n*** HAVEN PANIC ***\n");
	hv_printk("  %s\n", msg);
	hv_printk("  Halting.\n");

	/* Spin forever */
	while (1) {
		__asm__ volatile("wfi" : : : "memory");
	}
}
