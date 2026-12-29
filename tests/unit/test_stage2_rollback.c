/* SPDX-License-Identifier: Apache-2.0 */
/* H5-7 (docs/methodology/stage2/20261229-a5-haven): when the arch layer
 * fails part way through a region, stage-2 admission leaves nothing of
 * that partition mapped.
 *
 * stage2.c is built with HAVEN_ARCH_ARM64 against the fake arch layer
 * below: hv_arch_stage2_map() maps page by page into a page bitmap and,
 * on the armed call, maps the first half of the region and returns
 * HV_ENOMEM (a table pool running out in the middle of a region). The
 * checks: after hv_stage2_map_partition() or hv_stage2_add_regions()
 * fails, no page of the failed call is still mapped, and pages mapped
 * before the call stay mapped. */

#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "haven/stage2.h"

#define IPA_WINDOW 0x40000000ULL /* fake IPA space [0x4000_0000, +64 MiB) */
#define NPAGES (0x4000000ULL / 0x1000ULL)

/* The arch layer stage2.c calls under HAVEN_ARCH_ARM64. */
hv_status_t hv_arch_stage2_init_partition(hv_u32 partition_id);
hv_status_t hv_arch_stage2_map(hv_u32 partition_id, hv_u64 ipa, hv_u64 pa,
			       hv_u64 size, hv_u32 flags);
hv_status_t hv_arch_stage2_unmap(hv_u32 partition_id, hv_u64 ipa, hv_u64 size);
void hv_arch_stage2_flush_tlb(void);

static unsigned char mapped[3][NPAGES];
static int fail_on_call; /* 1-based hv_arch_stage2_map call to fail */
static int map_calls;

static hv_u64 page_of(hv_u64 ipa)
{
	assert(ipa >= IPA_WINDOW && ipa < IPA_WINDOW + NPAGES * 0x1000ULL);
	return (ipa - IPA_WINDOW) / 0x1000ULL;
}

hv_status_t hv_arch_stage2_init_partition(hv_u32 partition_id)
{
	assert(partition_id < 3U);
	return HV_OK;
}

hv_status_t hv_arch_stage2_map(hv_u32 partition_id, hv_u64 ipa, hv_u64 pa,
			       hv_u64 size, hv_u32 flags)
{
	hv_u64 n = size / 0x1000ULL;
	hv_u64 p;

	(void)pa;
	(void)flags;
	++map_calls;
	if (map_calls == fail_on_call) {
		for (p = 0U; p < n / 2U; ++p) {
			mapped[partition_id][page_of(ipa) + p] = 1U;
		}
		return HV_ENOMEM;
	}
	for (p = 0U; p < n; ++p) {
		mapped[partition_id][page_of(ipa) + p] = 1U;
	}
	return HV_OK;
}

hv_status_t hv_arch_stage2_unmap(hv_u32 partition_id, hv_u64 ipa, hv_u64 size)
{
	hv_u64 p;

	for (p = 0U; p < size / 0x1000ULL; ++p) {
		mapped[partition_id][page_of(ipa) + p] = 0U;
	}
	return HV_OK;
}

void hv_arch_stage2_flush_tlb(void)
{
}

static hv_u64 count_mapped(hv_u32 id)
{
	hv_u64 p;
	hv_u64 c = 0U;

	for (p = 0U; p < NPAGES; ++p) {
		c += mapped[id][p];
	}
	return c;
}

static void reset(int fail)
{
	memset(mapped, 0, sizeof(mapped));
	map_calls = 0;
	fail_on_call = fail;
	assert(hv_stage2_init() == HV_OK);
}

/* Three regions of 4 pages; PAs clear of HAVEN's reserved ranges. */
static const struct hv_mem_region regs[3] = {
	{.ipa_base = 0x40000000ULL,
	 .pa_base = 0xB0000000ULL,
	 .size = 0x4000ULL,
	 .attrs = HV_MEM_RWX},
	{.ipa_base = 0x40100000ULL,
	 .pa_base = 0xB0100000ULL,
	 .size = 0x4000ULL,
	 .attrs = HV_MEM_RWX},
	{.ipa_base = 0x40200000ULL,
	 .pa_base = 0xB0200000ULL,
	 .size = 0x4000ULL,
	 .attrs = HV_MEM_RWX},
};

static void test_map_partition_rollback(void)
{
	int fail;

	for (fail = 1; fail <= 3; ++fail) {
		struct hv_partition_mem cfg = {.partition_id = 1U,
					       .regions = regs,
					       .region_count = 3U};

		reset(fail);
		assert(hv_stage2_map_partition(&cfg) == HV_ENOMEM);
		assert(count_mapped(1U) == 0U);
		/* Not admitted: the partition can be mapped again. */
		assert(hv_stage2_unmap_partition(1U) == HV_EPERM);
		fail_on_call = 0;
		assert(hv_stage2_map_partition(&cfg) == HV_OK);
		assert(count_mapped(1U) == 12U);
		printf("[PASS] map_partition: failure in region %d leaves "
		       "nothing mapped\n",
		       fail - 1);
	}
}

static void test_add_regions_rollback(void)
{
	int fail;

	for (fail = 1; fail <= 2; ++fail) {
		struct hv_partition_mem base = {.partition_id = 2U,
						.regions = regs,
						.region_count = 1U};
		struct hv_partition_mem add = {.partition_id = 2U,
					       .regions = &regs[1],
					       .region_count = 2U};

		/* Call 1 maps the base region; the armed call is in add. */
		reset(fail + 1);
		assert(hv_stage2_map_partition(&base) == HV_OK);
		assert(hv_stage2_add_regions(&add) == HV_ENOMEM);
		/* The base region stays; nothing of the failed call. */
		assert(count_mapped(2U) == 4U);
		assert(mapped[2][page_of(regs[1].ipa_base)] == 0U);
		assert(mapped[2][page_of(regs[2].ipa_base)] == 0U);
		printf("[PASS] add_regions: failure in added region %d leaves "
		       "only the base region\n",
		       fail - 1);
	}
}

int main(void)
{
	test_map_partition_rollback();
	test_add_regions_rollback();
	printf("test_stage2_rollback: all checks passed\n");
	return 0;
}
