/* SPDX-License-Identifier: Apache-2.0 */
/*
 * tests/demos/guest_a_shared.c - partition A reads the cluster's shared page
 * (HAVEN_SHARED_PAGE, docs/architecture/cockpit-demo.md W2b).
 *
 * 1. Waits (up to 15 s on the virtual counter) for partition B's record to
 *    appear: B publishes from its cluster loop, which starts after B's own
 *    tests, about 4.5 s after power-on.
 * 2. Reads it twice, one second apart, with the sequence lock of
 *    guest_shared.h, and prints both reads:
 *      "PARTITION_A: shared read ticks=T misses=M beat=B speed=S seq=Q"
 * 3. Tries one store into the page. A's stage-2 mapping is read only, so
 *    HAVEN logs a denied stage-2 violation at A's IPA and ignores the store;
 *    A then reads the word back and prints whether it changed.
 * 4. Reads one word in the 4 KiB below the page, where A has no mapping;
 *    HAVEN must deny it (S5-2 of cockpit-demo.md makes it B's RAM).
 * 5. Prints "PARTITION_A: shared test done".
 */

#include "guest_shared.h"
#include <stdint.h>

#define UART_BASE 0x09000000UL
#define UART_FR (UART_BASE + 0x18UL)
#define WAIT_S 15U
#define POISON 0xBADC0DEU

static void put(const char *s)
{
	while (*s) {
		while (*(volatile uint32_t *)UART_FR & 0x20U) /* TXFF */
			;
		*(volatile uint32_t *)UART_BASE = (uint32_t)(unsigned char)*s++;
	}
}

static void put_u32(uint32_t v)
{
	char b[11];
	int i = 10;

	b[i] = '\0';
	do {
		b[--i] = (char)('0' + v % 10U);
		v /= 10U;
	} while (v != 0U && i > 0);
	put(&b[i]);
}

static uint64_t now(uint64_t *freq)
{
	uint64_t v;

	__asm__ volatile("mrs %0, cntfrq_el0" : "=r"(*freq));
	__asm__ volatile("isb\n\tmrs %0, cntvct_el0" : "=r"(v));
	return v;
}

/* One consistent copy of the record; 0 if none in 1000 tries. */
static int read_record(struct guest_shared *out)
{
	const volatile struct guest_shared *sh =
		(const volatile struct guest_shared *)SHARED_A_IPA;

	for (int tries = 0; tries < 1000; tries++) {
		uint32_t s1 = sh->seq, s2;

		if (s1 & 1U)
			continue;
		__asm__ volatile("dmb ishld" ::: "memory");
		out->magic = sh->magic;
		out->ticks = sh->ticks;
		out->misses = sh->misses;
		out->beat = sh->beat;
		out->speed_kmh = sh->speed_kmh;
		__asm__ volatile("dmb ishld" ::: "memory");
		s2 = sh->seq;
		if (s1 == s2) {
			out->seq = s1;
			return 1;
		}
	}
	return 0;
}

static void report(const struct guest_shared *r)
{
	put("PARTITION_A: shared read ticks=");
	put_u32(r->ticks);
	put(" misses=");
	put_u32(r->misses);
	put(" beat=");
	put_u32(r->beat);
	put(" speed=");
	put_u32(r->speed_kmh);
	put(" seq=");
	put_u32(r->seq);
	put("\r\n");
}

void guest_a_shared_test(void)
{
	/* A word past the record, which B never writes. */
	volatile uint32_t *word = (volatile uint32_t *)(SHARED_A_IPA + 0x100U);
	struct guest_shared r = {0};
	uint64_t freq, t0 = now(&freq), t;

	while (!(read_record(&r) && r.magic == SHARED_MAGIC)) {
		if (now(&freq) - t0 > freq * WAIT_S) {
			put("PARTITION_A: shared page: no record from partition B\r\n");
			put("PARTITION_A: shared test done\r\n");
			return;
		}
	}
	report(&r);
	t = now(&freq);
	while (now(&freq) - t < freq)
		;
	if (read_record(&r))
		report(&r);

	/* The store HAVEN must refuse: A's mapping is read only. */
	put("PARTITION_A: shared write attempted\r\n");
	*word = POISON;
	put(*word == POISON ? "PARTITION_A: shared write took effect\r\n" :
			      "PARTITION_A: shared write had no effect\r\n");

	/* The page next below the shared page is partition B's RAM if A's
	 * window ever reaches past the share (S5-2); A has nothing there, so
	 * HAVEN must deny the read. */
	put("PARTITION_A: read below the page attempted\r\n");
	put(*(volatile uint32_t *)(SHARED_A_IPA - 0x1000U) == 0U ?
		    "PARTITION_A: read below the page: zero\r\n" :
		    "PARTITION_A: read below the page: data\r\n");
	put("PARTITION_A: shared test done\r\n");
}

#ifdef GUEST_A_GPIO_POKE
/* The cluster's GPIO is partition B's (cockpit-demo.md W3): A tries once to
 * turn B's output pins into inputs (GPIODIR = 0). HAVEN must deny it; if
 * the store lands, B's pins stop driving, which the host sees. */
void guest_a_gpio_poke(void)
{
	put("PARTITION_A: GPIO write attempted\r\n");
	*(volatile uint32_t *)0x09030400UL = 0U;
	put("PARTITION_A: GPIO poke done\r\n");
}
#endif
