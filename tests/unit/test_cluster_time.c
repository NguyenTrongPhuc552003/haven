/* SPDX-License-Identifier: Apache-2.0 */
/* H5-11 (docs/methodology/stage2/20261229-a5-haven): the cluster loop's
 * lateness in nanoseconds and its miss count (tests/demos/
 * guest_cluster_time.h, used by guest_b_cluster.c).
 *
 * Checks (host, L1 evidence only):
 *   1. ticks to ns is exact for small values and does not wrap after
 *      18.4 s of lateness at a 1 GHz counter (the old late * 1e9 / freq
 *      gave 0.0737 s for 18.5 s), nor at QEMU's 62.5 MHz.
 *   2. misses add every skipped period (no 0xffff cap per period) and
 *      saturate at 0xffffffff with the saturation flag set. */

#include <assert.h>
#include <stdint.h>
#include <stdio.h>

#include "tests/demos/guest_cluster_time.h"

#define GHZ 1000000000ULL
#define QEMU_HZ 62500000ULL

static void test_ns(void)
{
	assert(cluster_ticks_to_ns(0U, GHZ) == 0U);
	assert(cluster_ticks_to_ns(1U, GHZ) == 1U);
	assert(cluster_ticks_to_ns(1U, QEMU_HZ) == 16U); /* 16 ns per tick */
	assert(cluster_ticks_to_ns(QEMU_HZ / 1000U, QEMU_HZ) == 1000000U);
	/* 18.5 s late at 1 GHz: late * 1e9 overflows 64 bits here. */
	assert(cluster_ticks_to_ns(18500000000ULL, GHZ) == 18500000000ULL);
	assert(18500000000ULL * GHZ / GHZ != 18500000000ULL);
	/* An hour late at 62.5 MHz, and the largest whole-second value. */
	assert(cluster_ticks_to_ns(3600ULL * QEMU_HZ, QEMU_HZ) ==
	       3600ULL * GHZ);
	assert(cluster_ticks_to_ns(3600ULL * QEMU_HZ + 1U, QEMU_HZ) ==
	       3600ULL * GHZ + 16U);
	printf("[PASS] ticks to ns: exact and no wrap past 18 s at 1 GHz\n");
}

static void test_misses(void)
{
	uint32_t sat = 0U;

	assert(cluster_add_misses(0U, 0U, &sat) == 0U && sat == 0U);
	/* More than 0xffff in one period counts in full. */
	assert(cluster_add_misses(5U, 0x30000U, &sat) == 0x30005U && sat == 0U);
	assert(cluster_add_misses(0xfffffff0U, 0xfU, &sat) == 0xffffffffU &&
	       sat == 0U);
	/* One more does not fit: saturated, flagged. */
	assert(cluster_add_misses(0xfffffff0U, 0x10U, &sat) == 0xffffffffU &&
	       sat == 1U);
	sat = 0U;
	assert(cluster_add_misses(0U, 0x100000000ULL, &sat) == 0xffffffffU &&
	       sat == 1U);
	/* The flag stays set. */
	assert(cluster_add_misses(0U, 1U, &sat) == 1U && sat == 1U);
	printf("[PASS] misses: every period counts, saturation flagged\n");
}

int main(void)
{
	test_ns();
	test_misses();
	printf("test_cluster_time: all checks passed\n");
	return 0;
}
