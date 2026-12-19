/* SPDX-License-Identifier: Apache-2.0 */
/**
 * Unit tests for hv_el1_boot_regs (src/core/boot_protocol.c): the rows of
 * Linux's booting.rst for a kernel entered at EL1, on three CPUs' ID
 * registers (docs/methodology/stage2/20261212-el1-boot-protocol/, B1).
 *
 * @file tests/unit/test_boot_protocol.c
 */

#include <assert.h>
#include <haven/boot_protocol.h>
#include <stdio.h>

#define F(v, lo) ((hv_u64)(v) << (lo))

/* Cortex-A72 like: none of the rows' features. */
static void test_none(void)
{
	struct hv_id_regs id = {0};
	struct hv_el1_boot b;

	id.pfr0 = F(1, 24); /* GICv3 only, not a row */
	hv_el1_boot_regs(&id, &b);
	assert(b.hcr_set == 0U);
	assert(!b.has_hcrx && !b.has_sve && !b.has_sme && !b.has_fgt);
	printf("[PASS] no features: nothing to write\n");
}

/* Cortex-A710 like: Pointer Authentication, FGT, SVE; no HCX, no SME. */
static void test_a710(void)
{
	struct hv_id_regs id = {0};
	struct hv_el1_boot b;

	id.isar1 = F(1, 8) | F(1, 28); /* API, GPI */
	id.mmfr0 = F(1, 56); /* FGT */
	id.pfr0 = F(1, 32); /* SVE */
	hv_el1_boot_regs(&id, &b);
	assert(b.hcr_set == (HV_HCR_API | HV_HCR_APK));
	assert(!b.has_hcrx);
	assert(b.has_sve && b.zcr == 0xFU);
	assert(!b.has_sme);
	assert(b.has_fgt && b.hfgrtr == 0U && b.hfgwtr == 0U &&
	       b.hfgitr == 0U && b.hdfgrtr == 0U && b.hdfgwtr == 0U);
	printf("[PASS] PAuth, FGT, SVE: API and APK, ZCR, no fine-grained trap\n");
}

/* QEMU max like: every row. */
static void test_max(void)
{
	struct hv_id_regs id = {0};
	struct hv_el1_boot b;

	id.isar2 = F(1, 12) | F(1, 16); /* APA3, MOPS */
	id.mmfr1 = F(1, 40); /* HCX */
	id.mmfr3 = F(1, 0) | F(1, 8); /* TCRX, S1PIE */
	id.mmfr0 = F(2, 56); /* FGT2 counts as FGT */
	id.pfr0 = F(1, 32);
	id.pfr1 = F(2, 24); /* SME2 */
	id.smfr0 = 1ULL << 63; /* FA64 */
	hv_el1_boot_regs(&id, &b);
	assert(b.hcr_set == (HV_HCR_API | HV_HCR_APK));
	assert(b.has_hcrx && b.hcrx == (HV_HCRX_MSCEN | HV_HCRX_TCR2EN));
	assert(b.has_sme && b.smcr == (0xFU | HV_SMCR_FA64 | HV_SMCR_EZT0));
	assert(b.has_fgt);
	assert(b.hfgrtr == (HV_HFGxTR_NTPIDR2_EL0 | HV_HFGxTR_NSMPRI_EL1 |
			    HV_HFGxTR_NPIR_EL1 | HV_HFGxTR_NPIRE0_EL1));
	assert(b.hfgwtr == b.hfgrtr);
	printf("[PASS] every row: HCRX MSCEn (no MCE2) and TCR2En, SME, n-bits\n");
}

/* HCX without MOPS or TCR2 still writes HCRX_EL2 (UNKNOWN at reset). */
static void test_hcx_alone(void)
{
	struct hv_id_regs id = {0};
	struct hv_el1_boot b;

	id.mmfr1 = F(1, 40);
	hv_el1_boot_regs(&id, &b);
	assert(b.has_hcrx && b.hcrx == 0U);
	/* SME without FGT: SMCR only, no fine-grained write */
	id.pfr1 = F(1, 24);
	hv_el1_boot_regs(&id, &b);
	assert(b.has_sme && b.smcr == 0xFU && !b.has_fgt);
	printf("[PASS] HCX alone: HCRX_EL2 = 0; SME alone: SMCR only\n");
}

/* The cases the review asked for (B1a). */
static void test_more(void)
{
	struct hv_id_regs id = {0};
	struct hv_el1_boot b;

	id.isar2 = F(1, 8); /* PAuth through GPA3 only */
	hv_el1_boot_regs(&id, &b);
	assert(b.hcr_set == (HV_HCR_API | HV_HCR_APK));

	id.isar2 = 0U;
	id.pfr1 = F(1, 24); /* SME without FA64, with FGT */
	id.mmfr0 = F(1, 56);
	hv_el1_boot_regs(&id, &b);
	assert(b.smcr == 0xFU);
	assert(b.hfgrtr == (HV_HFGxTR_NTPIDR2_EL0 | HV_HFGxTR_NSMPRI_EL1));

	id.pfr1 = 0U; /* S1PIE alone, with FGT */
	id.mmfr3 = F(1, 8);
	hv_el1_boot_regs(&id, &b);
	assert(!b.has_sme && !b.has_hcrx);
	assert(b.hfgrtr == (HV_HFGxTR_NPIR_EL1 | HV_HFGxTR_NPIRE0_EL1));
	assert(b.hfgwtr == b.hfgrtr);
	printf("[PASS] PAuth via GPA3, SME without FA64, S1PIE alone\n");
}

/* MTE (20261219-mte-row, M5): ATA from FEAT_MTE2 on, not for FEAT_MTE. */
static void test_mte(void)
{
	struct hv_id_regs id = {0};
	struct hv_el1_boot b;

	id.pfr1 = F(1, 8); /* FEAT_MTE: instructions only, no tags */
	hv_el1_boot_regs(&id, &b);
	assert(b.hcr_set == 0U);

	id.pfr1 = F(2, 8); /* FEAT_MTE2 */
	hv_el1_boot_regs(&id, &b);
	assert(b.hcr_set == HV_HCR_ATA);

	id.pfr1 = F(3, 8) | F(2, 24); /* FEAT_MTE3 with SME2 */
	id.isar1 = F(1, 4); /* and Pointer Authentication */
	hv_el1_boot_regs(&id, &b);
	assert(b.hcr_set == (HV_HCR_ATA | HV_HCR_API | HV_HCR_APK));
	assert(b.has_sme);
	printf("[PASS] MTE: ATA for MTE 2 and 3, not for MTE 1\n");
}

int main(void)
{
	test_none();
	test_a710();
	test_max();
	test_hcx_alone();
	test_more();
	test_mte();
	return 0;
}
