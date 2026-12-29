/* SPDX-License-Identifier: Apache-2.0 */
/* W2a (docs/architecture/cockpit-demo.md, section 2): single-writer shared
 * regions in stage-2 admission.
 *
 * Checks (host, L1 evidence only - no hardware binding is exercised):
 *   1. A region pair flagged HV_REGION_SHARED, same PA range, one writer,
 *      is admitted in two partitions.
 *   2. Refused with HV_EPERM, leaving no state for the second partition:
 *      two writers; a size or base mismatch; the flag on one side only; a
 *      third partition on the same range; an ordinary PA overlap (as before).
 *   3. Refused with HV_EINVAL: a shared region that is Device or executable,
 *      and unknown region flags.
 *   4. hv_stage2_partition_contains_pa() ignores shared regions, so a DMA
 *      window can never target shared memory.
 *   5. The rule counts partitions, not regions (H5-8, 20261229-a5-haven):
 *      a partition with two read-only windows on the same share and a
 *      writer in another partition get the same answer in both orders. */

#include <assert.h>
#include <stdio.h>

#include "haven/stage2.h"

#define RAM_A 0x88000000ULL /* above HAVEN's image (H5-3) */
#define RAM_B 0x90000000ULL
#define SHARED 0xA0000000ULL
#define SZ 0x200000ULL

static struct hv_mem_region ram(hv_u64 pa)
{
	struct hv_mem_region r = {.ipa_base = 0x40000000ULL,
				  .pa_base = pa,
				  .size = SZ,
				  .attrs = HV_MEM_RWX};
	return r;
}

static struct hv_mem_region shared(hv_u64 pa, hv_u64 size, hv_u64 attrs,
				   hv_u64 flags)
{
	struct hv_mem_region r = {.ipa_base = 0x70000000ULL,
				  .pa_base = pa,
				  .size = size,
				  .attrs = attrs,
				  .flags = flags};
	return r;
}

/* Map partition id with its RAM at ram_pa and one more region. */
static hv_status_t map2(hv_u32 id, hv_u64 ram_pa, struct hv_mem_region extra)
{
	static struct hv_mem_region regs[8][2];
	struct hv_partition_mem cfg = {
		.partition_id = id, .regions = regs[id], .region_count = 2U};

	regs[id][0] = ram(ram_pa);
	regs[id][1] = extra;
	return hv_stage2_map_partition(&cfg);
}

static const hv_u64 RO = HV_MEM_R;
static const hv_u64 RW = HV_MEM_R | HV_MEM_W;

static void reset(void)
{
	assert(hv_stage2_init() == HV_OK);
}

static void test_single_writer_pair(void)
{
	reset();
	assert(map2(1U, RAM_A, shared(SHARED, SZ, RO, HV_REGION_SHARED)) == HV_OK);
	assert(map2(2U, RAM_B, shared(SHARED, SZ, RW, HV_REGION_SHARED)) == HV_OK);
	/* The order does not matter: writer first, reader second. */
	reset();
	assert(map2(2U, RAM_B, shared(SHARED, SZ, RW, HV_REGION_SHARED)) == HV_OK);
	assert(map2(1U, RAM_A, shared(SHARED, SZ, RO, HV_REGION_SHARED)) == HV_OK);
	/* Two readers are one writer short of a channel, but not a hazard. */
	reset();
	assert(map2(1U, RAM_A, shared(SHARED, SZ, RO, HV_REGION_SHARED)) == HV_OK);
	assert(map2(2U, RAM_B, shared(SHARED, SZ, RO, HV_REGION_SHARED)) == HV_OK);
}

/* The second partition is refused and leaves no state: it can be mapped
 * afterwards with only its RAM. */
static void refused(struct hv_mem_region first, struct hv_mem_region second,
		    hv_status_t want)
{
	struct hv_mem_region only_ram[1];
	struct hv_partition_mem cfg = {
		.partition_id = 2U, .regions = only_ram, .region_count = 1U};

	reset();
	assert(map2(1U, RAM_A, first) == HV_OK);
	assert(map2(2U, RAM_B, second) == want);
	assert(hv_stage2_unmap_partition(2U) == HV_EPERM);
	only_ram[0] = ram(0xC0000000ULL); /* clear of every case's regions */
	assert(hv_stage2_map_partition(&cfg) == HV_OK);
}

static void test_refusals(void)
{
	/* Two writers. */
	refused(shared(SHARED, SZ, RW, HV_REGION_SHARED),
		shared(SHARED, SZ, RW, HV_REGION_SHARED), HV_EPERM);
	/* Size mismatch: the second covers more than the first. */
	refused(shared(SHARED, SZ, RO, HV_REGION_SHARED),
		shared(SHARED, 2U * SZ, RW, HV_REGION_SHARED), HV_EPERM);
	/* Base mismatch, overlapping by all but one page. */
	refused(shared(SHARED, SZ, RO, HV_REGION_SHARED),
		shared(SHARED + 0x1000ULL, SZ, RW, HV_REGION_SHARED), HV_EPERM);
	/* The flag on one side only, either side. */
	refused(shared(SHARED, SZ, RO, HV_REGION_SHARED),
		shared(SHARED, SZ, RW, 0U), HV_EPERM);
	refused(shared(SHARED, SZ, RO, 0U),
		shared(SHARED, SZ, RW, HV_REGION_SHARED), HV_EPERM);
	/* An ordinary PA overlap, as before W2a. */
	refused(shared(SHARED, SZ, RW, 0U), shared(SHARED, SZ, RW, 0U),
		HV_EPERM);
	/* Partition 2's RAM over partition 1's shared region. */
	refused(shared(RAM_B, SZ, RO, HV_REGION_SHARED),
		shared(SHARED, SZ, RW, HV_REGION_SHARED), HV_EPERM);
}

static void test_third_partition(void)
{
	reset();
	assert(map2(1U, RAM_A, shared(SHARED, SZ, RO, HV_REGION_SHARED)) == HV_OK);
	assert(map2(2U, RAM_B, shared(SHARED, SZ, RW, HV_REGION_SHARED)) == HV_OK);
	assert(map2(3U, 0xB0000000ULL, shared(SHARED, SZ, RO, HV_REGION_SHARED)) ==
	       HV_EPERM);
	assert(hv_stage2_unmap_partition(3U) == HV_EPERM);
}

static void test_invalid_shared(void)
{
	reset();
	assert(map2(1U, RAM_A,
		    shared(SHARED, SZ, HV_MEM_DEVICE_RW, HV_REGION_SHARED)) ==
	       HV_EINVAL);
	assert(map2(1U, RAM_A, shared(SHARED, SZ, HV_MEM_R | HV_MEM_X,
				      HV_REGION_SHARED)) == HV_EINVAL);
	assert(map2(1U, RAM_A, shared(SHARED, SZ, RO, 1ULL << 5)) == HV_EINVAL);
	assert(hv_stage2_unmap_partition(1U) == HV_EPERM);
}

static void test_contains_pa_ignores_shared(void)
{
	reset();
	assert(map2(2U, RAM_B, shared(SHARED, SZ, RW, HV_REGION_SHARED)) == HV_OK);
	assert(hv_stage2_partition_contains_pa(2U, RAM_B, 0x1000ULL) == HV_OK);
	assert(hv_stage2_partition_contains_pa(2U, SHARED, 0x1000ULL) == HV_EPERM);
}

/* Map partition id with its RAM and two windows on the same share. */
static hv_status_t map3(hv_u32 id, hv_u64 ram_pa, struct hv_mem_region w0,
			struct hv_mem_region w1)
{
	static struct hv_mem_region regs[8][3];
	struct hv_partition_mem cfg = {
		.partition_id = id, .regions = regs[id], .region_count = 3U};

	regs[id][0] = ram(ram_pa);
	regs[id][1] = w0;
	regs[id][2] = w1;
	return hv_stage2_map_partition(&cfg);
}

static void test_two_windows_order_independent(void)
{
	struct hv_mem_region w0 = shared(SHARED, SZ, RO, HV_REGION_SHARED);
	struct hv_mem_region w1 = shared(SHARED, SZ, RO, HV_REGION_SHARED);
	struct hv_mem_region wr = shared(SHARED, SZ, RW, HV_REGION_SHARED);
	struct hv_mem_region w1_rw = shared(SHARED, SZ, RW, HV_REGION_SHARED);

	w1.ipa_base = 0x72000000ULL;
	w1_rw.ipa_base = 0x72000000ULL;

	/* Reader with two windows first, then the writer. */
	reset();
	assert(map3(1U, RAM_A, w0, w1) == HV_OK);
	assert(map2(2U, RAM_B, wr) == HV_OK);
	/* Writer first, then the reader with two windows: the same answer. */
	reset();
	assert(map2(2U, RAM_B, wr) == HV_OK);
	assert(map3(1U, RAM_A, w0, w1) == HV_OK);

	/* Still one other partition only: a third is refused either way. */
	assert(map2(3U, 0xB0000000ULL, shared(SHARED, SZ, RO,
					      HV_REGION_SHARED)) == HV_EPERM);
	reset();
	assert(map3(1U, RAM_A, w0, w1) == HV_OK);
	assert(map2(3U, 0xB0000000ULL, shared(SHARED, SZ, RO,
					      HV_REGION_SHARED)) == HV_OK);
	assert(map2(2U, RAM_B, wr) == HV_EPERM);

	/* Two writers stay refused in both orders when one of the windows
	 * is writable. */
	reset();
	assert(map3(1U, RAM_A, w0, w1_rw) == HV_OK);
	assert(map2(2U, RAM_B, wr) == HV_EPERM);
	reset();
	assert(map2(2U, RAM_B, wr) == HV_OK);
	assert(map3(1U, RAM_A, w0, w1_rw) == HV_EPERM);
	printf("[PASS] two windows on one share: same answer in both orders\n");
}

int main(void)
{
	test_single_writer_pair();
	test_refusals();
	test_third_partition();
	test_invalid_shared();
	test_contains_pa_ignores_shared();
	test_two_windows_order_independent();
	printf("test_stage2_shared: all checks passed\n");
	return 0;
}
