/* SPDX-License-Identifier: Apache-2.0 */
/* ARM64 EL2 CPU initialization for the Haven hypervisor. */

#include <asm/cpu_map.h>
#include <asm/sysregs.h>
#include <haven/boot_protocol.h>
#include <stdint.h>

/* -----------------------------------------------------------------------
 * hv_arch_cpu_init - configure EL2 control registers on the current CPU.
 *
 * Must be called once per CPU before any guest activity.
 * Configures:
 *   - HCR_EL2:  enable stage-2 translation, IRQ/FIQ/SError routing to EL2
 *   - SCTLR_EL2: enable I/D caches at EL2 (Haven code cached)
 *   - VTCR_EL2:  39-bit IPA space, 4KB granule, 3-level walk
 *   - VTTBR_EL2: VMID=0 (no-translation initial state)
 *   - MDCR_EL2:  no debug/PMU traps
 *   - CPTR_EL2:  allow FP/NEON in guests (TFP=0)
 *   - HSTR_EL2:  no system register traps
 *   - ICC_SRE_EL2: enable GICv3 system register interface
 *   - the registers Linux's booting.rst asks of EL2 for a kernel entered
 *     at EL1, per the CPU's features (el1_boot_protocol below)
 * ----------------------------------------------------------------------- */

/* Write what hv_el1_boot_regs derives from this CPU's ID registers
 * (docs/methodology/stage2/20261212-el1-boot-protocol/). Called after
 * CPTR_EL2 leaves FP, SVE and SME untrapped, which ZCR_EL2 and SMCR_EL2
 * writes need. Encodings: HCRX_EL2 S3_4_C1_C2_2, ZCR_EL2 S3_4_C1_C2_0,
 * SMCR_EL2 S3_4_C1_C2_6, HFGRTR/HFGWTR/HFGITR_EL2 S3_4_C1_C1_4/5/6,
 * HDFGRTR/HDFGWTR_EL2 S3_4_C3_C1_4/5, CNTHCTL_EL2 S3_4_C14_C1_0. */
static void el1_boot_protocol(void)
{
	struct hv_id_regs id;
	struct hv_el1_boot b;
	uint64_t cnthctl;

	__asm__ volatile("mrs %0, id_aa64pfr0_el1" : "=r"(id.pfr0));
	__asm__ volatile("mrs %0, id_aa64pfr1_el1" : "=r"(id.pfr1));
	__asm__ volatile("mrs %0, id_aa64isar1_el1" : "=r"(id.isar1));
	__asm__ volatile("mrs %0, s3_0_c0_c6_2" : "=r"(id.isar2));
	__asm__ volatile("mrs %0, id_aa64mmfr0_el1" : "=r"(id.mmfr0));
	__asm__ volatile("mrs %0, id_aa64mmfr1_el1" : "=r"(id.mmfr1));
	__asm__ volatile("mrs %0, s3_0_c0_c7_3" : "=r"(id.mmfr3));
	__asm__ volatile("mrs %0, s3_0_c0_c4_5" : "=r"(id.smfr0));
	hv_el1_boot_regs(&id, &b);

	if (b.hcr_set != 0U)
		write_sysreg(HCR_HAVEN_DEFAULT | b.hcr_set, hcr_el2);
	if (b.has_hcrx)
		__asm__ volatile("msr s3_4_c1_c2_2, %0" : : "r"(b.hcrx));
	if (b.has_sve)
		__asm__ volatile("msr s3_4_c1_c2_0, %0" : : "r"(b.zcr));
	if (b.has_sme)
		__asm__ volatile("msr s3_4_c1_c2_6, %0" : : "r"(b.smcr));
	if (b.has_fgt) {
		__asm__ volatile("msr s3_4_c1_c1_4, %0" : : "r"(b.hfgrtr));
		__asm__ volatile("msr s3_4_c1_c1_5, %0" : : "r"(b.hfgwtr));
		__asm__ volatile("msr s3_4_c1_c1_6, %0" : : "r"(b.hfgitr));
		__asm__ volatile("msr s3_4_c3_c1_4, %0" : : "r"(b.hdfgrtr));
		__asm__ volatile("msr s3_4_c3_c1_5, %0" : : "r"(b.hdfgwtr));
	}
	/* Architected timer: EL1 reads of the physical counter not trapped */
	__asm__ volatile("mrs %0, s3_4_c14_c1_0" : "=r"(cnthctl));
	__asm__ volatile("msr s3_4_c14_c1_0, %0" : : "r"(cnthctl | 1U));
	isb();
}

void hv_arch_cpu_init(void)
{
	uint64_t hcr;
	uint64_t sctlr;

	/* HCR_EL2: VM=1 (stage-2 on), RW=1 (EL1 AArch64),
   * IMO/FMO/AMO=1 (route virtual exceptions to EL2),
   * TSC=1 (trap SMC to EL2 so guests can't bypass us). */
	hcr = HCR_HAVEN_DEFAULT;
	write_sysreg(hcr, hcr_el2);
	isb();

	/* VTCR_EL2: 39-bit IPA, 4KB, 3-level walk, 40-bit PA,
   * IRGN/ORGN = WB RA WA (inner/outer write-back), IS shareable */
	write_sysreg(VTCR_HAVEN_DEFAULT, vtcr_el2);

	/* VTTBR_EL2: start with VMID=0, no translation table
   * (will be set per-partition at context switch time). */
	write_sysreg(0, vttbr_el2);

	/* SCTLR_EL2: enable I and D caches at EL2.
   * SP alignment check off (hypervisor uses explicit alignment).
   * WXN off (hypervisor code is not writable). */
	sctlr = read_sysreg(sctlr_el2);
	sctlr |= SCTLR_EL2_I | SCTLR_EL2_C | SCTLR_EL2_RES1;
	sctlr &= ~(SCTLR_EL2_A | SCTLR_EL2_SA | SCTLR_EL2_WXN);
	write_sysreg(sctlr, sctlr_el2);

	/* MDCR_EL2: no PMU/debug traps; let guests manage their own PMU. */
	write_sysreg(0, mdcr_el2);

	/* CPTR_EL2: TFP=0 so FP/SIMD is available to guests without trapping.
   * TZ=0 so SVE is available if present. RES1 bits must stay set. */
	write_sysreg(CPTR_EL2_RES1, cptr_el2);
	isb();
	el1_boot_protocol();

	/* HSTR_EL2: no system register traps (cp15 accessible at EL1). */
	write_sysreg(HSTR_EL2_NONE, hstr_el2);

	/* ICC_SRE_EL2: enable GICv3 CPU interface system registers,
   * disable FIQ/IRQ bypass, allow EL1 to use ICC_SRE_EL1. */
	write_sysreg(ICC_SRE_EL2_SRE | ICC_SRE_EL2_DFB | ICC_SRE_EL2_DIB |
			     ICC_SRE_EL2_ENABLE,
		     icc_sre_el2);
	isb();

	/* Enable virtual CPU interface and set default virtual machine control. */
	write_sysreg(ICH_HCR_EN, ich_hcr_el2);
	write_sysreg(ICH_VMCR_DEFAULT, ich_vmcr_el2);

	/* Install exception vector table */
	extern void hv_install_vectors(void);
	hv_install_vectors();

	isb();
}

/* -----------------------------------------------------------------------
 * Logical CPU map (FINDINGS B3, asm/cpu_map.h).
 *
 * Each platform defines hv_cpu_mpidr[] and hv_cpu_count, boot CPU first.
 * No weak default here: GCC folded a weak const default into this file,
 * so the platform's count was ignored in C while boot.S used it (seen in
 * control L5, 2026-11-02).
 * ----------------------------------------------------------------------- */
uint32_t hv_arch_cpu_id(void)
{
	uint64_t mpidr = read_sysreg(mpidr_el1) & HV_MPIDR_AFF_MASK;
	uint32_t n = hv_cpu_count < HV_MAX_CPUS ? hv_cpu_count : HV_MAX_CPUS;

	for (uint32_t i = 0; i < n; i++) {
		if (hv_cpu_mpidr[i] == mpidr)
			return i;
	}
	return HV_CPU_INVALID;
}

uint64_t hv_arch_logical_mpidr(uint32_t cpu)
{
	if (cpu >= hv_cpu_count || cpu >= HV_MAX_CPUS)
		return HV_CPU_INVALID;
	return hv_cpu_mpidr[cpu];
}

/* -----------------------------------------------------------------------
 * hv_arch_wfi - wait for interrupt (CPU idle loop).
 * ----------------------------------------------------------------------- */
void hv_arch_wfi(void)
{
	__asm__ volatile("wfi" : : : "memory");
}

/* -----------------------------------------------------------------------
 * hv_arch_nop - explicit NOP for spinloop delays.
 * ----------------------------------------------------------------------- */
void hv_arch_nop(void)
{
	__asm__ volatile("yield" : : : "memory");
}
/* -----------------------------------------------------------------------
 * hv_arch_psci_log_error - decode and log a PSCI error return code.
 *
 * Called from hv_arch_psci_cpu_on (boot.S) when the HVC #0 PSCI call
 * returns a non-zero (error) value in x0.
 *
 * PSCI error codes (ARM PSCI 1.2, Section 5.2.2):
 *   0    SUCCESS
 *  -1    NOT_SUPPORTED
 *  -2    INVALID_PARAMETERS
 *  -3    DENIED
 *  -4    ALREADY_ON
 *  -5    ON_PENDING
 *  -6    INTERNAL_FAILURE
 *  -7    NOT_PRESENT
 *  -8    DISABLED
 *  -9    INVALID_ADDRESS
 * ----------------------------------------------------------------------- */

extern void hv_printk(const char *fmt, ...);

void hv_arch_psci_log_error(int32_t err)
{
	const char *msg;

	switch (err) {
	case 0:
		msg = "SUCCESS";
		break; /* never reached */
	case -1:
		msg = "NOT_SUPPORTED";
		break;
	case -2:
		msg = "INVALID_PARAMETERS";
		break;
	case -3:
		msg = "DENIED";
		break;
	case -4:
		msg = "ALREADY_ON";
		break;
	case -5:
		msg = "ON_PENDING";
		break;
	case -6:
		msg = "INTERNAL_FAILURE";
		break;
	case -7:
		msg = "NOT_PRESENT";
		break;
	case -8:
		msg = "DISABLED";
		break;
	case -9:
		msg = "INVALID_ADDRESS";
		break;
	default:
		msg = "UNKNOWN";
		break;
	}

	hv_printk("HAVEN: PSCI CPU_ON error %d (%s)\n", (int)err, msg);
}