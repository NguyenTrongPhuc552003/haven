/* SPDX-License-Identifier: Apache-2.0 */
/**
 * What EL2 must set before a partition enters Linux at EL1: the rows of
 * Linux's Documentation/arch/arm64/booting.rst for a kernel entered at EL1
 * with EL2 present (docs/methodology/stage2/20261212-el1-boot-protocol/).
 *
 * Portable: arch/arm64/cpu.c reads the ID registers and writes the result.
 *
 * @file src/core/boot_protocol.c
 */

#include <haven/boot_protocol.h>

/* The 4-bit ID field at bit `lo` of `reg`. */
static hv_u64 id_field(hv_u64 reg, unsigned int lo)
{
	return (reg >> lo) & 0xFULL;
}

void hv_el1_boot_regs(const struct hv_id_regs *id, struct hv_el1_boot *out)
{
	hv_u64 pauth = id_field(id->isar1, 4U) | id_field(id->isar1, 8U) |
		       id_field(id->isar1, 24U) | id_field(id->isar1, 28U) |
		       id_field(id->isar2, 8U) | id_field(id->isar2, 12U);
	hv_u64 sme = id_field(id->pfr1, 24U);
	hv_u64 nbits = 0U; /* HFGRTR/HFGWTR_EL2 bits that must be 1 */

	/* field by field: a struct assignment becomes a memset call, and
	 * HAVEN links without a C library */
	out->hcr_set = 0U;
	out->hcrx = 0U;
	out->zcr = 0U;
	out->smcr = 0U;
	out->hfgrtr = 0U;
	out->hfgwtr = 0U;
	out->hfgitr = 0U;
	out->hdfgrtr = 0U;
	out->hdfgwtr = 0U;
	out->has_hcrx = 0;
	out->has_sve = 0;
	out->has_sme = 0;
	out->has_fgt = 0;

	/* Pointer authentication: HCR_EL2.APK and API */
	if (pauth != 0U)
		out->hcr_set |= HV_HCR_APK | HV_HCR_API;

	/* FEAT_HCX: HCRX_EL2 is written (its reset value is UNKNOWN), with
	 * MOPS (MSCEn, MCE2) and TCR2 (TCR2En) where present */
	if (id_field(id->mmfr1, 40U) != 0U) {
		out->has_hcrx = 1;
		if (id_field(id->isar2, 16U) != 0U)
			out->hcrx |= HV_HCRX_MSCEN | HV_HCRX_MCE2;
		if (id_field(id->mmfr3, 0U) != 0U)
			out->hcrx |= HV_HCRX_TCR2EN;
	}

	/* SVE: one ZCR_EL2.LEN on every CPU */
	if (id_field(id->pfr0, 32U) != 0U) {
		out->has_sve = 1;
		out->zcr = HV_SVE_SME_LEN_MAX;
	}

	/* SME: SMCR_EL2.LEN, FA64, EZT0 (SME2); TPIDR2_EL0 and SMPRI_EL1
	 * not trapped */
	if (sme != 0U) {
		out->has_sme = 1;
		out->smcr = HV_SVE_SME_LEN_MAX;
		if ((id->smfr0 >> 63) != 0U)
			out->smcr |= HV_SMCR_FA64;
		if (sme >= 2U)
			out->smcr |= HV_SMCR_EZT0;
		nbits |= HV_HFGxTR_NTPIDR2_EL0 | HV_HFGxTR_NSMPRI_EL1;
	}

	/* S1PIE: PIR_EL1 and PIRE0_EL1 not trapped */
	if (id_field(id->mmfr3, 8U) != 0U)
		nbits |= HV_HFGxTR_NPIR_EL1 | HV_HFGxTR_NPIRE0_EL1;

	/* FEAT_FGT: the fine-grained trap registers are written (UNKNOWN at
	 * reset): the n-bits above set, every other bit 0, so nothing traps */
	if (id_field(id->mmfr0, 56U) != 0U) {
		out->has_fgt = 1;
		out->hfgrtr = nbits;
		out->hfgwtr = nbits;
	}
}
