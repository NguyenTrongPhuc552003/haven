/* SPDX-License-Identifier: Apache-2.0 */
/* H5-3 (docs/methodology/stage2/20261229-a5-haven): stage-2 admission
 * keeps partitions off HAVEN's own memory and MMIO.
 *
 * Checks (host, L1 evidence only - no hardware binding is exercised):
 *   1. A partition region over each range HAVEN keeps (its image and table
 *      pool, the GIC distributor, ITS and redistributors, the SMMU it
 *      programs, its console when no partition owns that UART) is refused
 *      with HV_EPERM, whole or by one page, and leaves no state.
 *   2. hv_stage2_partition_contains_pa() refuses a DMA window there.
 *   3. The platform's own partition layout (src/core/partition.c's regions
 *      for the platform's memory.h) is still admitted, partition A's UART
 *      included.
 * Built once per platform and console choice (tests/CMakeLists.txt). The
 * expected ranges are written here from the platform header, not taken
 * from stage2.c's table. */

#include <assert.h>
#include <stdio.h>

#include "haven/stage2.h"

#if defined(HAVEN_PLATFORM_CIX_P1)
#include "src/platform/cix-p1/memory.h"
#else
#include "src/platform/qemu-virt/memory.h"
#endif

struct range {
	hv_u64 base;
	hv_u64 size;
	const char *name;
};

static const struct range reserved[] = {
	{HAVEN_LOAD_PA, HAVEN_SIZE, "HAVEN image and table pool"},
#if defined(HAVEN_PLATFORM_CIX_P1)
	{CIX_GIC_DIST_BASE, 0x10000ULL, "GIC distributor"},
	{CIX_GIC_REDIST_BASE, CIX_GIC_REDIST_SIZE, "GIC redistributors"},
	{CIX_SMMU0_BASE, 0x20000ULL, "SMMU0"},
	{CIX_HAVEN_CONSOLE_BASE, 0x1000ULL, "HAVEN console"},
#else
	{QEMU_GIC_DIST_BASE, 0x10000ULL, "GIC distributor"},
	{0x08080000ULL, 0x20000ULL, "GIC ITS"},
	{QEMU_GIC_REDIST_BASE, 0x80000ULL, "GIC redistributors"},
	{QEMU_SMMU_BASE, 0x20000ULL, "SMMUv3"},
#if defined(HAVEN_CONSOLE_UART) && HAVEN_CONSOLE_UART == 1
	{0x09040000ULL, 0x1000ULL, "HAVEN console (second PL011)"},
#endif
#endif
};

#define NRESERVED (sizeof(reserved) / sizeof(reserved[0]))

/* RAM well clear of every reserved range, for partition 2. */
#if defined(HAVEN_PLATFORM_CIX_P1)
#define FREE_RAM 0x180000000ULL
#else
#define FREE_RAM 0xB0000000ULL
#endif

static hv_status_t map_one(hv_u32 id, hv_u64 ipa, hv_u64 pa, hv_u64 size,
			   hv_u64 attrs)
{
	struct hv_mem_region r = {
		.ipa_base = ipa, .pa_base = pa, .size = size, .attrs = attrs};
	struct hv_partition_mem cfg = {
		.partition_id = id, .regions = &r, .region_count = 1U};

	return hv_stage2_map_partition(&cfg);
}

static void test_each_reserved_range_refused(void)
{
	hv_u32 i;

	for (i = 0U; i < NRESERVED; ++i) {
		const struct range *r = &reserved[i];
		hv_u64 last = r->base + r->size - 0x1000ULL;

		assert(hv_stage2_init() == HV_OK);
		/* The whole range, as Normal RAM and as Device MMIO. */
		assert(map_one(1U, r->base, r->base, r->size, HV_MEM_RWX) ==
		       HV_EPERM);
		assert(map_one(1U, r->base, r->base, r->size,
			       HV_MEM_DEVICE_RW) == HV_EPERM);
		/* One page: its first and its last. */
		assert(map_one(1U, r->base, r->base, 0x1000ULL,
			       HV_MEM_DEVICE_RW) == HV_EPERM);
		assert(map_one(1U, last, last, 0x1000ULL, HV_MEM_DEVICE_RW) ==
		       HV_EPERM);
		/* A larger region that only touches it. */
		assert(map_one(1U, 0x40000000ULL, r->base - 0x1000ULL,
			       0x2000ULL, HV_MEM_RWX) == HV_EPERM);
		/* No state was left: the partition is not mapped. */
		assert(hv_stage2_unmap_partition(1U) == HV_EPERM);

		/* Neither added to a mapped partition. */
		assert(map_one(2U, 0x40000000ULL, FREE_RAM, 0x200000ULL,
			       HV_MEM_RWX) == HV_OK);
		{
			struct hv_mem_region extra = {.ipa_base = r->base,
						      .pa_base = r->base,
						      .size = 0x1000ULL,
						      .attrs =
							      HV_MEM_DEVICE_RW};
			struct hv_partition_mem add = {.partition_id = 2U,
						       .regions = &extra,
						       .region_count = 1U};
			assert(hv_stage2_add_regions(&add) == HV_EPERM);
		}
		/* A DMA window over it is refused. */
		assert(hv_stage2_partition_contains_pa(2U, r->base,
						       0x1000ULL) == HV_EPERM);
		assert(hv_stage2_partition_contains_pa(2U, FREE_RAM,
						       0x1000ULL) == HV_OK);
		printf("[PASS] refused: %s [0x%llx, +0x%llx)\n", r->name,
		       (unsigned long long)r->base,
		       (unsigned long long)r->size);
	}
}

/* The platform's partition layout, as src/core/partition.c builds it. */
static void test_platform_layout_admitted(void)
{
	struct hv_mem_region a[6];
	struct hv_mem_region b[3];
	hv_u32 na = 0U;
	hv_u32 nb = 0U;

	a[na++] = (struct hv_mem_region){.ipa_base = PART_A_IPA_BASE,
					 .pa_base = PART_A_PA_BASE,
					 .size = PART_A_SIZE,
					 .attrs = HV_MEM_RWX};
#ifdef PART_A_UART_BASE
	/* Partition A's UART; on qemu-virt by default also HAVEN's console,
	 * which HAVEN shares with A, so it is not reserved. */
	a[na++] = (struct hv_mem_region){.ipa_base = PART_A_UART_BASE,
					 .pa_base = PART_A_UART_BASE,
					 .size = 0x1000ULL,
					 .attrs = HV_MEM_DEVICE_RW};
#endif
#ifdef PART_A_RO_IPA_BASE
	a[na++] = (struct hv_mem_region){.ipa_base = PART_A_RO_IPA_BASE,
					 .pa_base = PART_A_RO_PA_BASE,
					 .size = PART_A_RO_SIZE,
					 .attrs = HV_MEM_R};
	a[na++] = (struct hv_mem_region){.ipa_base = SHARED_PAGE_A_IPA,
					 .pa_base = SHARED_PAGE_PA,
					 .size = SHARED_PAGE_SIZE,
					 .attrs = HV_MEM_R,
					 .flags = HV_REGION_SHARED};
#endif
#ifdef PART_A_DMA_SID
	a[na++] = (struct hv_mem_region){.ipa_base = PART_A_DMA_CFG_PA,
					 .pa_base = PART_A_DMA_CFG_PA,
					 .size = 0x1000ULL,
					 .attrs = HV_MEM_DEVICE | HV_MEM_R};
	a[na++] = (struct hv_mem_region){.ipa_base = PART_A_DMA_BAR_PA,
					 .pa_base = PART_A_DMA_BAR_PA,
					 .size = PART_A_DMA_BAR_SIZE,
					 .attrs = HV_MEM_DEVICE_RW};
#endif
	b[nb++] = (struct hv_mem_region){.ipa_base = PART_B_IPA_BASE,
					 .pa_base = PART_B_PA_BASE,
					 .size = PART_B_SIZE,
					 .attrs = HV_MEM_RWX};
#ifdef PART_B_GPIO_BASE
	b[nb++] = (struct hv_mem_region){.ipa_base = PART_B_GPIO_BASE,
					 .pa_base = PART_B_GPIO_BASE,
					 .size = PART_B_GPIO_SIZE,
					 .attrs = HV_MEM_DEVICE_RW};
	b[nb++] = (struct hv_mem_region){.ipa_base = SHARED_PAGE_B_IPA,
					 .pa_base = SHARED_PAGE_PA,
					 .size = SHARED_PAGE_SIZE,
					 .attrs = HV_MEM_R | HV_MEM_W,
					 .flags = HV_REGION_SHARED};
#endif

	assert(hv_stage2_init() == HV_OK);
	{
		struct hv_partition_mem ca = {
			.partition_id = 1U, .regions = a, .region_count = na};
		struct hv_partition_mem cb = {
			.partition_id = 2U, .regions = b, .region_count = nb};
		assert(hv_stage2_map_partition(&ca) == HV_OK);
		assert(hv_stage2_map_partition(&cb) == HV_OK);
	}
#ifdef PART_A_DMA_SID
	/* Partition A's DMA window lies in its RAM and is accepted. */
	assert(hv_stage2_partition_contains_pa(1U, PART_A_DMA_PA,
					       PART_A_DMA_SIZE) == HV_OK);
#endif
	printf("[PASS] platform layout admitted: A %u regions, B %u regions\n",
	       (unsigned)na, (unsigned)nb);
}

int main(void)
{
	test_each_reserved_range_refused();
	test_platform_layout_admitted();
	printf("test_stage2_reserved: all checks passed\n");
	return 0;
}
