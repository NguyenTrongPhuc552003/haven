/* SPDX-License-Identifier: Apache-2.0 */
/*
 * tests/demos/guest_cluster_time.h - the cluster loop's arithmetic
 * (guest_b_cluster.c), header-only so the host tests can check it
 * (tests/unit/test_cluster_time.c; 20261229-a5-haven, H5-11).
 */
#ifndef GUEST_CLUSTER_TIME_H
#define GUEST_CLUSTER_TIME_H

#include <stdint.h>

/* Counter ticks to nanoseconds without overflow: late * 1e9 / freq wraps
 * once late exceeds 2^64 / 1e9 ticks (about 18 s at a 1 GHz counter).
 * Whole seconds first, then the remainder, whose product with 1e9 stays
 * below 2^64 for any freq under 2^34 Hz. freq must not be 0. */
static inline uint64_t cluster_ticks_to_ns(uint64_t late, uint64_t freq)
{
	return (late / freq) * 1000000000ULL +
	       (late % freq) * 1000000000ULL / freq;
}

/* misses + skipped, saturating at 0xffffffff; *saturated is set to 1 when
 * the sum did not fit (it is never cleared here). */
static inline uint32_t cluster_add_misses(uint32_t misses, uint64_t skipped,
					  uint32_t *saturated)
{
	uint32_t room = 0xffffffffU - misses;

	if (skipped > room) {
		*saturated = 1U;
		return 0xffffffffU;
	}
	return misses + (uint32_t)skipped;
}

#endif
