/* SPDX-License-Identifier: Apache-2.0 */
/*
 * tests/demos/guest_shared.h - the cluster's shared page (HAVEN_SHARED_PAGE,
 * docs/architecture/cockpit-demo.md W2b).
 *
 * Partition B writes this record from its cluster loop (guest_b_cluster.c);
 * partition A reads it (guest_a_shared.c), and its stage-2 mapping is read
 * only. Single writer, so a sequence lock suffices: B makes seq odd, writes
 * the fields, makes seq even; a reader retries while seq is odd or changed.
 * The host reads the same PA over QMP. IPAs: src/platform/qemu-virt/memory.h.
 */
#ifndef GUEST_SHARED_H
#define GUEST_SHARED_H

#include <stdint.h>

#define SHARED_MAGIC 0x48564e53U /* "HVNS" */
#define SHARED_A_IPA 0x71000000UL
#define SHARED_B_IPA 0x64000000UL

struct guest_shared {
	uint32_t magic;
	uint32_t seq;
	uint32_t ticks;
	uint32_t misses;
	uint32_t beat;
	uint32_t speed_kmh; /* a gauge for the HMI: 0 to 120 and back, 24 s */
};

#endif
