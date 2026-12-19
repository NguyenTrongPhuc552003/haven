/* SPDX-License-Identifier: Apache-2.0 */
/*
 * arch/arm64/irq.c - EL2 IRQ virtualization via GICv3 List Registers.
 *
 * Implements the hardware path for virtual IRQ injection into guests.
 * The policy layer (src/core/exc/el2_exceptions.c) calls these after
 * validating IRQ ownership.
 *
 * GICv3 LR (List Register) layout (ICH_LR<n>_EL2):
 *   Bits [63:62] - State: 00=Invalid, 01=Pending, 10=Active, 11=Active+Pending
 *   Bit  [60]   - Group: 0=Group0, 1=Group1
 *   Bits [41:32] - pINTID (physical IRQ ID, for hardware IRQs)
 *   Bits [55:48] - Priority (GICv3 spec: ICH_LR<n>_EL2[55:48])
 *   Bits [9:0]  - vINTID (virtual IRQ ID sent to guest)
 */

#include <asm/gic.h>
#include <asm/sysregs.h>
#include <haven/cpu_state.h>
#include <haven/lr.h>
#include <haven/types.h>
#include <stdint.h>

/* -----------------------------------------------------------------------
 * LR encoding helpers - local to this file.
 * Use distinct prefix (HV_LR_) to avoid collision with sysregs.h ICH_LR_*.
 * Priority at bits [55:48] per GICv3 architecture reference (IHI0069).
 * ----------------------------------------------------------------------- */

#define HV_LR_STATE_MASK (3ULL << 62)
#define HV_LR_STATE_INVALID (0ULL << 62)
#define HV_LR_STATE_PENDING (1ULL << 62)
#define HV_LR_GROUP1 (1ULL << 60)
#define HV_LR_PRIORITY(p) (((uint64_t)(p) & 0xFFU) << 48)
#define HV_LR_VINTID(v) ((uint64_t)(v) & 0x3FFU)

static inline uint64_t make_lr(uint32_t virq, uint32_t priority)
{
	return HV_LR_STATE_PENDING | HV_LR_GROUP1 | HV_LR_PRIORITY(priority) |
	       HV_LR_VINTID(virq);
}

/* -----------------------------------------------------------------------
 * read_ich_lr / write_ich_lr
 *
 * GICv3 list registers are discrete system registers; they cannot be
 * indexed via a variable.  A switch statement is the only portable way
 * to select among ICH_LR0_EL2 .. ICH_LR15_EL2 at runtime.
 * ----------------------------------------------------------------------- */

/* Number of list registers this CPU implements: ICH_VTR_EL2.ListRegs
 * (bits [4:0]) holds the number minus one (FINDINGS I1).  QEMU's cortex-a72
 * implements 4; accessing ICH_LR<n>_EL2 beyond that is UNDEFINED. */
static unsigned int nr_lrs_hw(void)
{
	uint64_t vtr;

	__asm__ volatile("mrs %0, ich_vtr_el2" : "=r"(vtr));
	return (unsigned int)(vtr & 0x1fU) + 1U;
}

/* The LRs HAVEN uses: all, or at most HAVEN_TEST_LRS in a test build
 * (docs/methodology/stage2/20261124-lr-overflow/, row Q2b). */
static unsigned int nr_lrs(void)
{
	unsigned int n = nr_lrs_hw();

#ifdef HAVEN_TEST_LRS
	if (n > HAVEN_TEST_LRS)
		n = HAVEN_TEST_LRS;
#endif
	return n;
}

static uint64_t read_ich_lr(unsigned int n)
{
	uint64_t val = 0;

	switch (n) {
	case 0:
		__asm__ volatile("mrs %0, ich_lr0_el2" : "=r"(val));
		break;
	case 1:
		__asm__ volatile("mrs %0, ich_lr1_el2" : "=r"(val));
		break;
	case 2:
		__asm__ volatile("mrs %0, ich_lr2_el2" : "=r"(val));
		break;
	case 3:
		__asm__ volatile("mrs %0, ich_lr3_el2" : "=r"(val));
		break;
	case 4:
		__asm__ volatile("mrs %0, ich_lr4_el2" : "=r"(val));
		break;
	case 5:
		__asm__ volatile("mrs %0, ich_lr5_el2" : "=r"(val));
		break;
	case 6:
		__asm__ volatile("mrs %0, ich_lr6_el2" : "=r"(val));
		break;
	case 7:
		__asm__ volatile("mrs %0, ich_lr7_el2" : "=r"(val));
		break;
	case 8:
		__asm__ volatile("mrs %0, ich_lr8_el2" : "=r"(val));
		break;
	case 9:
		__asm__ volatile("mrs %0, ich_lr9_el2" : "=r"(val));
		break;
	case 10:
		__asm__ volatile("mrs %0, ich_lr10_el2" : "=r"(val));
		break;
	case 11:
		__asm__ volatile("mrs %0, ich_lr11_el2" : "=r"(val));
		break;
	case 12:
		__asm__ volatile("mrs %0, ich_lr12_el2" : "=r"(val));
		break;
	case 13:
		__asm__ volatile("mrs %0, ich_lr13_el2" : "=r"(val));
		break;
	case 14:
		__asm__ volatile("mrs %0, ich_lr14_el2" : "=r"(val));
		break;
	case 15:
		__asm__ volatile("mrs %0, ich_lr15_el2" : "=r"(val));
		break;
	default:
		break;
	}

	return val;
}

static void write_ich_lr(unsigned int n, uint64_t val)
{
	switch (n) {
	case 0:
		__asm__ volatile("msr ich_lr0_el2,  %0" : : "r"(val));
		break;
	case 1:
		__asm__ volatile("msr ich_lr1_el2,  %0" : : "r"(val));
		break;
	case 2:
		__asm__ volatile("msr ich_lr2_el2,  %0" : : "r"(val));
		break;
	case 3:
		__asm__ volatile("msr ich_lr3_el2,  %0" : : "r"(val));
		break;
	case 4:
		__asm__ volatile("msr ich_lr4_el2,  %0" : : "r"(val));
		break;
	case 5:
		__asm__ volatile("msr ich_lr5_el2,  %0" : : "r"(val));
		break;
	case 6:
		__asm__ volatile("msr ich_lr6_el2,  %0" : : "r"(val));
		break;
	case 7:
		__asm__ volatile("msr ich_lr7_el2,  %0" : : "r"(val));
		break;
	case 8:
		__asm__ volatile("msr ich_lr8_el2,  %0" : : "r"(val));
		break;
	case 9:
		__asm__ volatile("msr ich_lr9_el2,  %0" : : "r"(val));
		break;
	case 10:
		__asm__ volatile("msr ich_lr10_el2, %0" : : "r"(val));
		break;
	case 11:
		__asm__ volatile("msr ich_lr11_el2, %0" : : "r"(val));
		break;
	case 12:
		__asm__ volatile("msr ich_lr12_el2, %0" : : "r"(val));
		break;
	case 13:
		__asm__ volatile("msr ich_lr13_el2, %0" : : "r"(val));
		break;
	case 14:
		__asm__ volatile("msr ich_lr14_el2, %0" : : "r"(val));
		break;
	case 15:
		__asm__ volatile("msr ich_lr15_el2, %0" : : "r"(val));
		break;
	default:
		break;
	}
}

/* -----------------------------------------------------------------------
 * hv_arch_irq_enable - clear DAIF.I, enabling physical IRQs at EL2.
 * hv_arch_irq_disable - set DAIF.I, masking physical IRQs at EL2.
 *
 * DAIFClr/DAIFSet immediate field: bit 1 = I (IRQ mask).
 * ----------------------------------------------------------------------- */

void hv_arch_irq_enable(void)
{
	__asm__ volatile("msr daifclr, #2" : : : "memory");
}

void hv_arch_irq_disable(void)
{
	__asm__ volatile("msr daifset, #2" : : : "memory");
}

/* -----------------------------------------------------------------------
 * hv_arch_gic_el2_setup - configure EL2 virtual CPU interface.
 *
 * Programs:
 *   ICH_HCR_EL2  - enable virtual CPU interface (En = 1)
 *   ICH_VMCR_EL2 - guest view: Group1 enabled, FIQ bypass off,
 *                  AckCtl=0, CBPR=0, priority mask=0xFF (all unmasked)
 *
 * Called once per CPU during hypervisor bringup (after hv_arch_cpu_init).
 * ----------------------------------------------------------------------- */

void hv_arch_gic_el2_setup(void)
{
	/* Enable the virtual CPU interface. */
	write_sysreg(ICH_HCR_EN, ich_hcr_el2);
	isb();

	/*
   * ICH_VMCR_EL2 default for guests:
   *   VENG1 = 1  (Group 1 virtual interrupts enabled)
   *   VENG0 = 0  (Group 0 / secure FIQ disabled for normal guests)
   *   VACKCTL = 0 (no EOI-mode split)
   *   VCBPR = 0   (guest uses own BPR, not BPR0)
   *   VFIQBYP = 0 (FIQ bypass disabled - routed through LRs)
   *   VIRQBYP = 0 (IRQ bypass disabled - routed through LRs)
   *   VPMR [31:24] = 0xFF (lowest priority mask: all interrupts pass)
   */
	uint64_t vmcr = ICH_VMCR_VENG1 | (0xFFUL << ICH_VMCR_VPMR_SHIFT);
	write_sysreg(vmcr, ich_vmcr_el2);
	isb();
}

/* -----------------------------------------------------------------------
 * Physical interrupts taken at EL2 (HCR_EL2.IMO = 1).
 *
 * hv_arch_phys_irq_cpu_init opens the calling CPU's interface for Group 1
 * interrupts (ICC_PMR_EL1 = 0xF0 lets every priority above the lowest
 * through; ICC_IGRPEN1_EL1 = 1) and sets ICC_CTLR_EL1.EOImode = 1, so that
 * ICC_EOIR1_EL1 only drops priority and deactivation is separate.  The boot
 * CPU calls it through hv_arch_phys_irq_init; a secondary CPU calls it
 * before entering its partition.
 *
 * hv_arch_handle_phys_irq acknowledges each pending interrupt:
 *   - Haven's own (the SMMU event queue): handled, then EOI and DIR;
 *   - owned by the partition running on this CPU: injected as a virtual
 *     interrupt linked to the physical one (ICH_LR HW = 1), then EOI only;
 *     the partition's own EOI deactivates the physical interrupt.  The
 *     owner is checked against the running partition, not inferred from
 *     the routing, so a misrouted interrupt never reaches another
 *     partition;
 *   - anything else, or no free list register: EOI and DIR.  An SPI that
 *     cannot be delivered is also disabled in the distributor: a level
 *     interrupt nobody clears would otherwise fire again at once and keep
 *     the CPU in Haven (observed in QEMU before this rule).  A PPI is
 *     private to its CPU, so its owner is looked up for (INTID, this CPU)
 *     and an undeliverable PPI is disabled on this CPU only.
 * ----------------------------------------------------------------------- */

static uint32_t smmu_evtq_intid;

/* Partition running on each CPU (0: none), set just before Haven enters
 * it.  An interrupt is injected only into its owner. */
#define HV_ARCH_IRQ_MAX_CPUS 16U
static hv_u32 cpu_partition[HV_ARCH_IRQ_MAX_CPUS];
_Static_assert(sizeof(cpu_partition[0]) == 4,
	       "readback.py reads cpu_partition as 32-bit words");

void hv_arch_set_cpu_partition(uint32_t cpu, hv_u32 partition)
{
	if (cpu < HV_ARCH_IRQ_MAX_CPUS)
		__atomic_store_n(&cpu_partition[cpu], partition,
				 __ATOMIC_SEQ_CST);
}

/* A copy of HAVEN's partition table, for stopping a partition as a whole:
 * `out` holds at least 32 words; returns the number of CPUs. Sequentially
 * consistent with the setter, so a CPU that publishes its entry and then
 * reads its partition's "stopping" word, and a stopper that sets the word
 * and then takes this copy, cannot both miss each other
 * (20261205-partition-stop, v2). */
_Static_assert(HV_ARCH_IRQ_MAX_CPUS <= 32U,
	       "hv_partition_peers takes a 32-bit CPU mask");
hv_u32 hv_arch_cpu_partition_copy(hv_u32 *out)
{
	for (hv_u32 c = 0U; c < HV_ARCH_IRQ_MAX_CPUS; c++)
		out[c] = __atomic_load_n(&cpu_partition[c], __ATOMIC_SEQ_CST);
	return HV_ARCH_IRQ_MAX_CPUS;
}

/* Each CPU's lifecycle state, HV_CPU_STATE_* (include/haven/cpu_state.h),
 * written by that CPU only; read-back reads it (symbol hv_cpu_lifecycle). */
hv_u32 hv_cpu_lifecycle[HV_ARCH_IRQ_MAX_CPUS];
_Static_assert(sizeof(hv_cpu_lifecycle[0]) == 4,
	       "readback.py reads hv_cpu_lifecycle as 32-bit words");

void hv_arch_set_cpu_state(hv_u32 state)
{
	extern uint32_t hv_arch_cpu_id(void);
	uint32_t cpu = hv_arch_cpu_id();

	if (cpu < HV_ARCH_IRQ_MAX_CPUS)
		__atomic_store_n(&hv_cpu_lifecycle[cpu], state,
				 __ATOMIC_RELEASE);
}

#define ICC_CTLR_EOIMODE (1UL << 1)

/* LR overflow (docs/methodology/stage2/20261124-lr-overflow/): hardware
 * interrupts that found no free LR wait here, per CPU, until the
 * maintenance interrupt (ICH_HCR_EL2.UIE: at most one LR valid) says one
 * is free. Counts for the report: waited, delivered from the set, and
 * software interrupts made pending and active. */
static struct hv_lr_wait lr_wait[HV_ARCH_IRQ_MAX_CPUS];
static uint32_t lr_waited[HV_ARCH_IRQ_MAX_CPUS];
static uint32_t lr_drained[HV_ARCH_IRQ_MAX_CPUS];
static uint32_t lr_made_pa[HV_ARCH_IRQ_MAX_CPUS];

/* Open this CPU's physical interface: EOImode 1, every priority above the
 * lowest, Group 1 enabled.  Each CPU that runs a partition calls it. */
void hv_arch_phys_irq_cpu_init(void)
{
	extern uint32_t hv_arch_cpu_id(void);
	extern hv_status_t gic_v3_set_ppi_priority(uint32_t cpu, uint32_t irq,
						   uint8_t priority);
	extern hv_status_t gic_v3_enable_ppi(uint32_t cpu, uint32_t irq);
	unsigned int n = nr_lrs_hw(); /* every LR, also those a test build
					 * does not use */
	uint32_t cpu = hv_arch_cpu_id();

	/* Known virtual state before any injection (FINDINGS I1): every
	 * implemented list register invalid, no active virtual priority.
	 * Their reset values are UNKNOWN on hardware. */
	for (unsigned int i = 0; i < n; i++)
		write_ich_lr(i, 0);
	__asm__ volatile("msr ich_ap0r0_el2, xzr\n\tmsr ich_ap1r0_el2, xzr");
	isb();

	write_sysreg(read_sysreg(icc_ctlr_el1) | ICC_CTLR_EOIMODE,
		     icc_ctlr_el1);
	write_sysreg(0xF0UL, icc_pmr_el1);
	write_sysreg(1UL, icc_igrpen1_el1);
	isb();
	/* The maintenance interrupt, for interrupts that waited for an LR
	 * (lr_wait below); with fewer than two LRs nothing waits. */
	if (nr_lrs() >= 2U &&
	    gic_v3_set_ppi_priority(cpu, HV_MAINT_PPI, GIC_PRIO_HYPERVISOR) ==
		    HV_OK)
		(void)gic_v3_enable_ppi(cpu, HV_MAINT_PPI);
}

/*
 * The CPU that runs this is about to switch off (vCPU CPU_OFF, HC-06):
 * every physical interrupt HAVEN acknowledged for it and not yet handed
 * back is deactivated. A list register with HW = 1 links its virtual
 * interrupt to a physical one that stays active until the guest
 * deactivates; zeroing the register at the next start would leave the
 * physical one active for good (a PPI dead on this CPU, an SPI
 * everywhere). Interrupts still waiting for a list register were
 * acknowledged too. Then the virtual state is cleared.
 * Runs with interrupts masked at EL2 (from the PSCI trap).
 */
void hv_arch_phys_irq_cpu_quiesce(void)
{
	extern uint32_t hv_arch_cpu_id(void);
	unsigned int n = nr_lrs_hw();
	uint32_t cpu = hv_arch_cpu_id();
	hv_u32 id;

	for (unsigned int i = 0; i < n; i++) {
		uint64_t lr = read_ich_lr(i);

		/* HW [61] set, state [63:62] not invalid, physical INTID
		 * in [41:32] */
		if (((lr >> 61U) & 1U) != 0U && (lr >> 62U) != 0U)
			write_sysreg((lr >> 32U) & 0x3ffU, icc_dir_el1);
		write_ich_lr(i, 0);
	}
	if (cpu < HV_ARCH_IRQ_MAX_CPUS)
		while (hv_lr_wait_take(&lr_wait[cpu], &id))
			write_sysreg((uint64_t)id, icc_dir_el1);
	__asm__ volatile("msr ich_ap0r0_el2, xzr\n\tmsr ich_ap1r0_el2, xzr");
	isb();
}

void hv_arch_phys_irq_init(uint32_t smmu_intid)
{
	extern void hv_printk(const char *fmt, ...);

	smmu_evtq_intid = smmu_intid;
	hv_arch_phys_irq_cpu_init();
	hv_printk("HAVEN: GIC virtual interface: %u list registers\n",
		  nr_lrs());
}

/* Virtual interrupts delivered per CPU and INTID (0..63), reported when a
 * partition stops (Linux partition evidence, L3). */
#define HV_IRQ_COUNT_IDS 64U
static uint32_t delivered[HV_ARCH_IRQ_MAX_CPUS][HV_IRQ_COUNT_IDS];

static void count_delivery(uint32_t intid)
{
	extern uint32_t hv_arch_cpu_id(void);
	uint32_t cpu = hv_arch_cpu_id();

	if (cpu < HV_ARCH_IRQ_MAX_CPUS && intid < HV_IRQ_COUNT_IDS)
		delivered[cpu][intid]++;
}

void hv_arch_irq_report(uint32_t cpu)
{
	extern void hv_printk(const char *fmt, ...);

	if (cpu >= HV_ARCH_IRQ_MAX_CPUS)
		return;
	if (lr_waited[cpu] != 0U || lr_made_pa[cpu] != 0U)
		hv_printk("HAVEN: list registers on CPU %u: %u waited, %u "
			  "delivered later, %u made pending and active\n",
			  (unsigned)cpu, (unsigned)lr_waited[cpu],
			  (unsigned)lr_drained[cpu], (unsigned)lr_made_pa[cpu]);
	hv_printk("HAVEN: virtual interrupts delivered on CPU %u:",
		  (unsigned)cpu);
	for (uint32_t i = 0; i < HV_IRQ_COUNT_IDS; i++)
		if (delivered[cpu][i] != 0U)
			hv_printk(" %u x%u", (unsigned)i,
				  (unsigned)delivered[cpu][i]);
	hv_printk("\n");
}

/* Queue a virtual interrupt linked to physical intid (same number) in a free
 * list register.  Returns HV_OK or HV_ENOSPC. */
static void read_lrs(uint64_t *lrs, unsigned int n)
{
	for (unsigned int i = 0; i < n; i++)
		lrs[i] = read_ich_lr(i);
}

static hv_status_t inject_hw(uint32_t intid, uint32_t priority)
{
	uint64_t lrs[16];
	unsigned int n = nr_lrs(), slot = 0U;

	read_lrs(lrs, n);
	switch (hv_lr_choose(intid, lrs, n, &slot)) {
	case HV_LR_NOTHING: /* already pending, linked to it */
		return HV_OK;
	case HV_LR_WRITE:
		write_ich_lr(slot,
			     HV_LR_STATE_PENDING | ICH_LR_HW | HV_LR_GROUP1 |
				     HV_LR_PRIORITY(priority) |
				     ((uint64_t)intid << ICH_LR_PINTID_SHIFT) |
				     HV_LR_VINTID(intid));
		isb();
		count_delivery(intid);
		return HV_OK;
	default: /* full, or a copy active: wait */
		return HV_ENOSPC;
	}
}

/* Set ICH_HCR_EL2.UIE while anything waits on this CPU (`sgis`: SGIs
 * left in the request word), clear it otherwise. */
static void lr_uie(uint32_t here, uint32_t sgis)
{
	uint64_t h = read_sysreg(ich_hcr_el2);
	uint64_t want = (hv_lr_wait_any(&lr_wait[here]) || sgis != 0U) ?
				(h | ICH_HCR_UIE) :
				(h & ~ICH_HCR_UIE);

	if (nr_lrs() < 2U || want == h)
		return;
	write_sysreg(want, ich_hcr_el2);
	isb();
}

/* A hardware interrupt with no free LR: 1 if it now waits (the caller
 * drops its priority but does not deactivate it, so it cannot fire
 * again), 0 if it cannot wait. */
static int lr_wait_hw(uint32_t here, uint32_t intid)
{
	if (nr_lrs() < 2U || hv_lr_wait_add(&lr_wait[here], intid) != 0)
		return 0;
	lr_waited[here]++;
	lr_uie(here, 0U);
	return 1;
}

#ifdef HAVEN_TEST_LR_FULL
/* Test aid (row Q2): every HAVEN_TEST_LR_FULL-th hardware interrupt on a
 * CPU takes the overflow path although an LR may be free. */
static uint32_t lr_test_tick[HV_ARCH_IRQ_MAX_CPUS];
#endif

static hv_status_t inject_hw_first(uint32_t intid)
{
#ifdef HAVEN_TEST_LR_FULL
	extern uint32_t hv_arch_cpu_id(void);
	uint32_t here = hv_arch_cpu_id();

	if (here < HV_ARCH_IRQ_MAX_CPUS &&
	    ++lr_test_tick[here] % HAVEN_TEST_LR_FULL == 0U)
		return HV_ENOSPC;
#endif
	return inject_hw(intid, 0xa0U);
}

/* An interrupt for the partition running on this CPU (its owner is
 * checked against the running partition, not inferred from the routing):
 * injected, or waiting for an LR. Then its priority is dropped and the
 * guest's EOI deactivates it. 1 if so, 0 if it is not this partition's or
 * cannot wait. */
static int deliver_owned(uint64_t iar)
{
	extern uint32_t hv_arch_cpu_id(void);
	uint32_t here = hv_arch_cpu_id();
	extern hv_u32 hv_irq_owner_on(hv_u32 irq_id, hv_u32 cpu);
	uint32_t intid = (uint32_t)(iar & 0xffffffU);
	hv_u32 owner = hv_irq_owner_on(intid, here);

	if (owner == 0U || here >= HV_ARCH_IRQ_MAX_CPUS ||
	    owner != cpu_partition[here] ||
	    (inject_hw_first(intid) != HV_OK && !lr_wait_hw(here, intid)))
		return 0;
	write_sysreg(iar, icc_eoir1_el1); /* drop only */
	isb();
	return 1;
}

/* -----------------------------------------------------------------------
 * Requests between CPUs (multi-vcpu.md).  A virtual SGI for a vCPU on
 * another CPU, or a stop, is left in that CPU's request word and signalled
 * by HAVEN's own physical SGI 1 (ICC_SGI1R_EL1 written at EL2).  The
 * target CPU queues the SGIs in its own list registers; one it cannot
 * queue (no free list register) stays in the word, and the maintenance
 * interrupt (ICH_HCR_EL2.UIE, set by lr_uie) takes it once a list register
 * is free (docs/methodology/stage2/20261124-lr-overflow/).
 * ----------------------------------------------------------------------- */
#define HV_IPI_SGI 1U
#define HV_REQ_STOP (1U << 31)
static uint32_t cpu_requests[HV_ARCH_IRQ_MAX_CPUS];
static uint32_t cpu_stopped[HV_ARCH_IRQ_MAX_CPUS];

hv_status_t hv_arch_inject_virtual_irq(uint32_t virq, uint32_t priority);

static void send_ipi(uint32_t cpu)
{
	extern uint64_t hv_arch_logical_mpidr(uint32_t cpu);
	uint64_t m = hv_arch_logical_mpidr(cpu);
	uint64_t aff0 = m & 0xffU;
	uint64_t v;

	if (m == 0xffffffffU)
		return; /* not in the CPU map */
	v = (((m >> 32) & 0xffU) << 48) | (((m >> 16) & 0xffU) << 32) |
	    ((aff0 / 16U) << 44) | ((uint64_t)HV_IPI_SGI << 24) |
	    (((m >> 8) & 0xffU) << 16) | (1ULL << (aff0 % 16U));
	/* ICC_SGI1R_EL1 */
	__asm__ volatile("dsb ish\n\tmsr S3_0_C12_C11_5, %0\n\tisb"
			 :
			 : "r"(v)
			 : "memory");
}

void hv_arch_post_virtual_sgi(uint32_t cpu, uint32_t intid)
{
	if (cpu >= HV_ARCH_IRQ_MAX_CPUS || intid >= 16U)
		return;
	__atomic_fetch_or(&cpu_requests[cpu], 1U << intid, __ATOMIC_RELEASE);
	send_ipi(cpu);
}

static uint64_t counter_now(void)
{
	uint64_t v;

	__asm__ volatile("isb\n\tmrs %0, cntpct_el0" : "=r"(v));
	return v;
}

/* Ask `cpu` to stop its partition and park; 1 once it has committed to
 * park (it parked, or it is stopping the partition itself), 0 after
 * timeout_us. */
int hv_arch_stop_cpu(uint32_t cpu, uint64_t timeout_us)
{
	uint64_t ticks = (read_sysreg(cntfrq_el0) / 1000000U) * timeout_us;
	uint64_t start;

	if (cpu >= HV_ARCH_IRQ_MAX_CPUS)
		return 0;
	__atomic_fetch_or(&cpu_requests[cpu], HV_REQ_STOP, __ATOMIC_RELEASE);
	send_ipi(cpu);
	start = counter_now();
	while (counter_now() - start < ticks)
		if (__atomic_load_n(&cpu_stopped[cpu], __ATOMIC_ACQUIRE) != 0U)
			return 1;
	return 0;
}

/* The calling CPU is stopping its partition and will park: a peer that
 * stops the same partition at the same time stops waiting for it. */
void hv_arch_mark_stopped(uint32_t cpu)
{
	if (cpu < HV_ARCH_IRQ_MAX_CPUS)
		__atomic_store_n(&cpu_stopped[cpu], 1U, __ATOMIC_RELEASE);
}

/* A CPU leaving HAVEN (CPU_OFF, SMP3): no stale request on its return. */
void hv_arch_cpu_requests_reset(uint32_t cpu)
{
	if (cpu >= HV_ARCH_IRQ_MAX_CPUS)
		return;
	__atomic_store_n(&cpu_requests[cpu], 0U, __ATOMIC_RELEASE);
	__atomic_store_n(&cpu_stopped[cpu], 0U, __ATOMIC_RELEASE);
}

/* Take this CPU's requests: queue the virtual SGIs, or stop. */
static void take_requests(uint32_t here)
{
	extern void hv_printk(const char *fmt, ...);
	uint32_t req;
	uint32_t left = 0U;

	if (here >= HV_ARCH_IRQ_MAX_CPUS ||
	    __atomic_load_n(&cpu_requests[here], __ATOMIC_RELAXED) == 0U)
		return;
	req = __atomic_exchange_n(&cpu_requests[here], 0U, __ATOMIC_ACQUIRE);
	if ((req & HV_REQ_STOP) != 0U) {
		hv_arch_irq_report(here);
		hv_printk("HAVEN: partition stopped by its vCPU on another "
			  "CPU; CPU %u parked\n",
			  (unsigned)here);
		hv_arch_set_cpu_state(HV_CPU_STATE_STOPPED);
		__atomic_store_n(&cpu_stopped[here], 1U, __ATOMIC_RELEASE);
		for (;;)
			__asm__ volatile("wfe");
	}
	for (uint32_t i = 0; i < 16U; i++)
		if ((req & (1U << i)) != 0U &&
		    hv_arch_inject_virtual_irq(i, 0xa0U) != HV_OK)
			left |= 1U << i;
	if (left != 0U)
		__atomic_fetch_or(&cpu_requests[here], left, __ATOMIC_RELAXED);
	lr_uie(here, left);
}

/* The maintenance interrupt: LRs are free again. Waiting hardware
 * interrupts first, then the SGIs left in the request word. */
static void lr_drain(uint32_t here)
{
	hv_u32 id;

	if (here >= HV_ARCH_IRQ_MAX_CPUS)
		return;
	while (hv_lr_wait_take(&lr_wait[here], &id)) {
		if (inject_hw(id, 0xa0U) != HV_OK) {
			(void)hv_lr_wait_add(&lr_wait[here], id);
			break;
		}
		lr_drained[here]++;
	}
	take_requests(here);
	lr_uie(here, __atomic_load_n(&cpu_requests[here], __ATOMIC_RELAXED) &
			     0xFFFFU);
}

void hv_arch_handle_phys_irq(void)
{
	extern void hv_printk(const char *fmt, ...);
	extern void smmu_v3_service_irq(void);
	extern uint32_t hv_arch_cpu_id(void);
	extern int hv_arch_budget_expired(uint32_t cpu);
	extern hv_status_t gic_v3_disable_irq(uint32_t irq);
	extern hv_status_t gic_v3_disable_ppi(uint32_t cpu, uint32_t irq);

	/* Requests left over (no free list register last time). */
	take_requests(hv_arch_cpu_id());

	for (;;) {
		uint64_t iar = read_sysreg(icc_iar1_el1);
		uint32_t intid = (uint32_t)(iar & 0xffffffU);
		uint32_t here = hv_arch_cpu_id();

		if (intid >= 1020U && intid <= 1023U)
			break; /* spurious or none pending */
		if (intid == smmu_evtq_intid && intid != 0U) {
			smmu_v3_service_irq();
		} else if (intid == HV_CNTHP_PPI) {
			/* Budget spent: held at EL2 until the next period. */
			(void)hv_arch_budget_expired(here);
		} else if (intid == HV_IPI_SGI) {
			take_requests(here);
		} else if (intid == HV_MAINT_PPI) {
			lr_drain(here);
		} else if (deliver_owned(iar)) {
			continue;
		} else if (intid >= 32U) {
			(void)gic_v3_disable_irq(intid);
			hv_printk("HAVEN: IRQ %u not delivered, disabled\n",
				  (unsigned)intid);
		} else if (intid >= 16U) {
			/* A PPI is private: disable it on this CPU only (a
			 * level timer would storm). */
			(void)gic_v3_disable_ppi(here, intid);
			hv_printk("HAVEN: PPI %u on CPU %u not delivered, "
				  "disabled\n",
				  (unsigned)intid, (unsigned)here);
		}
		write_sysreg(iar, icc_eoir1_el1);
		write_sysreg(iar, icc_dir_el1);
		isb();
	}
}

/* -----------------------------------------------------------------------
 * hv_arch_inject_virtual_irq - inject a virtual IRQ into the current guest.
 *
 * One decision over the list registers HAVEN uses (hv_lr_choose): a vINTID
 * already pending is left as it is, one Active is made pending and active,
 * otherwise the first Invalid LR is written with State=Pending, Group1,
 * and the requested priority and vINTID.
 *
 * @virq:     virtual INTID to deliver to the guest (bits [9:0])
 * @priority: GIC priority byte; 0x00 = highest, 0xFF = lowest
 *
 * Returns HV_OK if the IRQ was enqueued, HV_ENOSPC if every implemented LR
 * is busy.
 * ----------------------------------------------------------------------- */

hv_status_t hv_arch_inject_virtual_irq(uint32_t virq, uint32_t priority)
{
	extern uint32_t hv_arch_cpu_id(void);
	uint64_t lrs[16];
	unsigned int n = nr_lrs(), slot = 0U;
	uint32_t here = hv_arch_cpu_id();

	/* The LRs belong to this CPU's vCPU, which does not run while HAVEN
	 * is here: read and write cannot race with the guest. */
	read_lrs(lrs, n);
	switch (hv_lr_choose(virq, lrs, n, &slot)) {
	case HV_LR_NOTHING: /* already pending */
		return HV_OK;
	case HV_LR_MAKE_PA: /* being handled: pending again */
		write_ich_lr(slot, lrs[slot] | HV_LR_ST_PENDING);
		isb();
		if (here < HV_ARCH_IRQ_MAX_CPUS)
			lr_made_pa[here]++;
		count_delivery(virq);
		return HV_OK;
	case HV_LR_WRITE:
		write_ich_lr(slot, make_lr(virq, priority));
		isb();
		count_delivery(virq);
		return HV_OK;
	default:
		return HV_ENOSPC;
	}
}

/* -----------------------------------------------------------------------
 * hv_arch_pending_virtual_irqs - count LRs in Pending or Active+Pending state.
 *
 * Used by the EL2 maintenance ISR to determine whether the guest still has
 * outstanding virtual interrupts before returning control.
 * ----------------------------------------------------------------------- */

uint32_t hv_arch_pending_virtual_irqs(void)
{
	uint32_t count = 0;
	unsigned int i;
	unsigned int n = nr_lrs();

	for (i = 0; i < n; i++) {
		uint64_t lr = read_ich_lr(i);
		uint64_t state = (lr >> 62) & 0x3ULL;

		/*
     * state == 1 (Pending) or state == 3 (Active+Pending).
     * Both have bit 0 of the 2-bit state field set.
     */
		if (state & 1ULL)
			count++;
	}

	return count;
}
