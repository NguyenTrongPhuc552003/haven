/* SPDX-License-Identifier: Apache-2.0 */
/*
 * arch/arm64/smp.c - secondary CPU ready handshake (FINDINGS B3).
 *
 * The secondary writes HV_CPU_READY into its own hv_cpu_state[] word once
 * its EL2 setup is complete, then waits; the primary waits a bounded time
 * for that word and answers through hv_cpu_go[]: HV_CPU_GO, or HV_CPU_ABORT
 * after a timeout.  The secondary enters its partition only on GO, so a
 * CPU that comes up late never enters a partition the primary has already
 * declared failed.  Each word has one writer.
 *
 * Ordering: store-release and load-acquire (STLR, LDAR) on 32-bit words,
 * plus SEV/WFE to avoid busy polling.  With EL2's stage-1 translation off
 * these words are Device memory, which no cache holds; with a future
 * cacheable inner-shareable mapping, hardware coherency keeps the same
 * protocol valid (FINDINGS A1 records the memory contract).
 */

#include <asm/cpu_map.h>
#include <asm/sysregs.h>
#include <stdint.h>

volatile uint32_t hv_cpu_state[HV_MAX_CPUS];
volatile uint32_t hv_cpu_go[HV_MAX_CPUS];
/* Why a CPU's set-up failed (HV_CPU_FAIL_*), written by that CPU before
 * its state word says FAILED (docs/methodology/stage2/20261203-failed-setup-report/). */
volatile uint32_t hv_cpu_fail[HV_MAX_CPUS];

static uint64_t counter(void)
{
	uint64_t v;

	__asm__ volatile("isb\n\tmrs %0, cntpct_el0" : "=r"(v));
	return v;
}

int hv_arch_cpu_wait_ready(uint32_t cpu, uint32_t *reason, uint64_t timeout_us)
{
	uint64_t freq = read_sysreg(cntfrq_el0);
	uint64_t ticks = (freq / 1000000U) * timeout_us;
	uint64_t start = counter();
	uint32_t answer = HV_CPU_ABORT;
	int failed = 0;

	if (cpu == 0U || cpu >= HV_MAX_CPUS || cpu >= hv_cpu_count)
		return 0;

	while (counter() - start < ticks) {
		uint32_t state =
			__atomic_load_n(&hv_cpu_state[cpu], __ATOMIC_ACQUIRE);

		if (state == HV_CPU_READY) {
			answer = HV_CPU_GO;
			break;
		}
		if (state == HV_CPU_FAILED) {
			failed = 1;
			if (reason)
				*reason = hv_cpu_fail[cpu];
			break;
		}
	}
	__atomic_store_n(&hv_cpu_go[cpu], answer, __ATOMIC_RELEASE);
	__asm__ volatile("dsb ish\n\tsev" ::: "memory");
	if (failed)
		return -1;
	return answer == HV_CPU_GO;
}

void hv_arch_cpu_report_failed(uint32_t cpu, uint32_t reason)
{
	if (cpu == 0U || cpu >= HV_MAX_CPUS)
		return;
	hv_cpu_fail[cpu] = reason;
	__atomic_store_n(&hv_cpu_state[cpu], HV_CPU_FAILED, __ATOMIC_RELEASE);
	__asm__ volatile("dsb ish\n\tsev" ::: "memory");
}

int hv_arch_cpu_report_ready(uint32_t cpu)
{
	uint32_t answer;

	if (cpu == 0U || cpu >= HV_MAX_CPUS)
		return 0;

	__atomic_store_n(&hv_cpu_state[cpu], HV_CPU_READY, __ATOMIC_RELEASE);
	__asm__ volatile("dsb ish\n\tsev" ::: "memory");
	while ((answer = __atomic_load_n(&hv_cpu_go[cpu], __ATOMIC_ACQUIRE)) ==
	       HV_CPU_WAIT)
		__asm__ volatile("wfe" ::: "memory");
	return answer == HV_CPU_GO;
}

/* -----------------------------------------------------------------------
 * Switching a secondary off and on again (multi-vCPU SMP3).
 * ----------------------------------------------------------------------- */
extern volatile uint64_t secondary_entry_addrs[];
extern int hv_arch_psci_cpu_off(void);
extern void hv_arch_cpu_requests_reset(uint32_t cpu);

void hv_arch_delay_us(uint64_t us)
{
	uint64_t ticks = (read_sysreg(cntfrq_el0) / 1000000U) * us;
	uint64_t start = counter();

	while (counter() - start < ticks)
		;
}

/* The calling secondary leaves HAVEN: its request word, mailbox and state
 * word are reset (it writes its own state word), then the firmware
 * switches it off. Returns only if the firmware refused. */
void hv_arch_cpu_off_self(uint32_t cpu)
{
	if (cpu == 0U || cpu >= HV_MAX_CPUS)
		return;
	hv_arch_cpu_requests_reset(cpu);
	secondary_entry_addrs[cpu] = ~0ULL;
	__atomic_store_n(&hv_cpu_state[cpu], HV_CPU_OFF, __ATOMIC_RELEASE);
	__asm__ volatile("dsb ish" ::: "memory");
	(void)hv_arch_psci_cpu_off();
}

/* Primary, before switching `cpu` on (again): wait up to timeout_us for its
 * state word to say OFF, then reset the answer word. 1 if it may start. */
int hv_arch_cpu_prepare_start(uint32_t cpu, uint64_t timeout_us)
{
	uint64_t ticks = (read_sysreg(cntfrq_el0) / 1000000U) * timeout_us;
	uint64_t start = counter();

	if (cpu == 0U || cpu >= HV_MAX_CPUS || cpu >= hv_cpu_count)
		return 0;
	while (__atomic_load_n(&hv_cpu_state[cpu], __ATOMIC_ACQUIRE) !=
	       HV_CPU_OFF)
		if (counter() - start >= ticks)
			return 0;
	__atomic_store_n(&hv_cpu_go[cpu], HV_CPU_WAIT, __ATOMIC_RELEASE);
	return 1;
}
