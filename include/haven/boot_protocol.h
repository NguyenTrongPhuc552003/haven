/* SPDX-License-Identifier: Apache-2.0 */
/**
 * What EL2 must set before a partition enters a Linux kernel at EL1.
 *
 * One row per CPU feature of Linux's Documentation/arch/arm64/booting.rst
 * ("if the kernel is entered at EL1 and EL2 is present"); field positions
 * from Linux's arch/arm64/tools/sysreg. The rows taken and the ones left
 * out: docs/methodology/stage2/20261212-el1-boot-protocol/.
 *
 * @file include/haven/boot_protocol.h
 */

#ifndef HAVEN_BOOT_PROTOCOL_H
#define HAVEN_BOOT_PROTOCOL_H

#include <haven/types.h>

/* The ID register values the rows depend on. */
struct hv_id_regs {
	hv_u64 pfr0; /* ID_AA64PFR0_EL1 */
	hv_u64 pfr1; /* ID_AA64PFR1_EL1 */
	hv_u64 isar1; /* ID_AA64ISAR1_EL1 */
	hv_u64 isar2; /* ID_AA64ISAR2_EL1 */
	hv_u64 mmfr0; /* ID_AA64MMFR0_EL1 */
	hv_u64 mmfr1; /* ID_AA64MMFR1_EL1 */
	hv_u64 mmfr3; /* ID_AA64MMFR3_EL1 */
	hv_u64 smfr0; /* ID_AA64SMFR0_EL1 */
};

/* What to write; a register is written only when its flag is set. */
struct hv_el1_boot {
	hv_u64 hcr_set; /* bits to add to HCR_EL2 */
	hv_u64 hcrx; /* HCRX_EL2, when has_hcrx */
	hv_u64 zcr; /* ZCR_EL2, when has_sve */
	hv_u64 smcr; /* SMCR_EL2, when has_sme */
	hv_u64 hfgrtr; /* HFGRTR_EL2, when has_fgt */
	hv_u64 hfgwtr; /* HFGWTR_EL2, when has_fgt */
	hv_u64 hfgitr; /* HFGITR_EL2, when has_fgt */
	hv_u64 hdfgrtr; /* HDFGRTR_EL2, when has_fgt */
	hv_u64 hdfgwtr; /* HDFGWTR_EL2, when has_fgt */
	int has_hcrx, has_sve, has_sme, has_fgt;
};

/* HCR_EL2 and HCRX_EL2 bits used by the rows */
#define HV_HCR_APK (1ULL << 40U)
#define HV_HCR_API (1ULL << 41U)
#define HV_HCR_ATA (1ULL << 56U)
#define HV_HCRX_MSCEN (1ULL << 11U)
#define HV_HCRX_TCR2EN (1ULL << 14U)
/* HFGRTR_EL2 / HFGWTR_EL2 negative-polarity bits (1: no trap) */
#define HV_HFGxTR_NSMPRI_EL1 (1ULL << 54U)
#define HV_HFGxTR_NTPIDR2_EL0 (1ULL << 55U)
#define HV_HFGxTR_NPIRE0_EL1 (1ULL << 57U)
#define HV_HFGxTR_NPIR_EL1 (1ULL << 58U)
/* SMCR_EL2 */
#define HV_SMCR_EZT0 (1ULL << 30U)
#define HV_SMCR_FA64 (1ULL << 31U)
#define HV_SVE_SME_LEN_MAX 0xFULL /* LEN [3:0]; CPUs clamp to what they have */

/* ID register fields the rows read (bit position of a 4-bit field) */
#define HV_ID_ISAR1_APA 4U
#define HV_ID_ISAR1_API 8U
#define HV_ID_ISAR1_GPA 24U
#define HV_ID_ISAR1_GPI 28U
#define HV_ID_ISAR2_GPA3 8U
#define HV_ID_ISAR2_APA3 12U
#define HV_ID_ISAR2_MOPS 16U
#define HV_ID_MMFR0_FGT 56U
#define HV_ID_MMFR1_HCX 40U
#define HV_ID_MMFR3_TCRX 0U
#define HV_ID_MMFR3_S1PIE 8U
#define HV_ID_PFR0_SVE 32U
#define HV_ID_PFR1_MTE 8U
#define HV_ID_PFR1_SME 24U
#define HV_ID_SMFR0_FA64 63U /* a 1-bit field */

/** Fill `out` from `id`: the rows of booting.rst this HAVEN implements. */
void hv_el1_boot_regs(const struct hv_id_regs *id, struct hv_el1_boot *out);

#endif /* HAVEN_BOOT_PROTOCOL_H */
