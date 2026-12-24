// SPDX-License-Identifier: Apache-2.0
/**
 * A fuzz target for HAVEN's EL2 code that a partition reaches: the
 * data-abort decoder and the MMIO dispatcher with the emulated GICv3
 * distributor and redistributor behind it, the vGIC registers directly,
 * PSCI calls, and trapped system register accesses.
 *
 * The first input byte picks the surface; the rest is the guest's side:
 * syndromes, addresses, register values, PSCI arguments. Each call checks
 * the properties isolation rests on, beyond what the sanitizers see:
 *  - an interrupt is enabled in hardware only if the partition owns it;
 *  - an emulated access writes no slot outside the saved register frame;
 *  - a decoded access has a size of 1, 2, 4 or 8 and a register 0..31;
 *  - PSCI starts only a listed vCPU that was off, and vCPU states stay
 *    ON, OFF or ON_PENDING;
 *  - an SGI injected or posted is an SGI (INTID < 16) for a known CPU.
 * A broken property aborts, which libFuzzer reports as a crash.
 *
 * Built two ways (tests/CMakeLists.txt): with clang's libFuzzer under
 * HAVEN_FUZZ (the quality gate's deep tier runs it), and as an ordinary
 * host test (HAVEN_FUZZ_STANDALONE) that runs a fixed-seed series of
 * inputs, or the files named on its command line, on every pull request.
 * docs/methodology/stage2/20261225-el2-fuzz.
 *
 * @file tests/fuzz/fuzz_el2.c
 */

#include <haven/mmio.h>
#include <haven/psci.h>
#include <haven/sysreg_trap.h>
#include <haven/vgic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NR_CPUS 2U
#define GUARD 0x5AFE5AFE5AFE5AFEULL
#define FRAME_SLOTS (HV_FRAME_SIZE / 8U)
#define GICD_BASE 0x08000000ULL
#define GICR_BASE 0x080A0000ULL
#define MAX_OPS 64U

static void broken(const char *what)
{
	(void)fprintf(stderr, "fuzz_el2: %s\n", what);
	abort();
}

/* ── the hooks and arch calls the models make ─────────────────────── */

static hv_u8 owned_bits[HV_VGIC_NR_IRQS / 8U];

static int owned(hv_u32 cpu, hv_u32 id)
{
	(void)cpu;
	return id < HV_VGIC_NR_IRQS && (owned_bits[id / 8U] >> (id % 8U)) & 1U;
}

static void hw_enable(hv_u32 cpu, hv_u32 id, int on)
{
	(void)on;
	if (cpu >= NR_CPUS || !owned(cpu, id))
		broken("hw_enable of an interrupt the partition does not own");
}

static const struct hv_vgic_hooks hooks = {owned, hw_enable};

void hv_printk(const char *fmt, ...)
{
	(void)fmt;
}

hv_status_t hv_arch_inject_virtual_irq(uint32_t virq, uint32_t priority)
{
	(void)priority;
	if (virq >= 16U)
		broken("a trapped SGI write injected a non-SGI");
	return HV_OK;
}

void hv_arch_post_virtual_sgi(uint32_t cpu, uint32_t intid)
{
	if (cpu >= NR_CPUS || intid >= 16U)
		broken("an SGI posted to an unknown CPU or with a non-SGI INTID");
}

/* ── input ────────────────────────────────────────────────────────── */

struct input {
	const uint8_t *p;
	size_t n;
};

static uint64_t take(struct input *in, unsigned bytes)
{
	uint64_t v = 0;

	for (unsigned i = 0; i < bytes && in->n > 0U; i++, in->p++, in->n--)
		v |= (uint64_t)*in->p << (8U * i);
	return v;
}

static hv_u32 access_size(struct input *in)
{
	return 1U << (take(in, 1) % 4U);
}

/* ── shared state ─────────────────────────────────────────────────── */

static struct hv_vgic vgic[NR_CPUS];
static struct hv_vgic *peers[NR_CPUS];
static hv_u64 frame[FRAME_SLOTS + 4U];

static void setup(struct input *in)
{
	for (hv_u32 i = 0; i < sizeof(owned_bits); i++)
		owned_bits[i] = (hv_u8)take(in, 1);
	for (hv_u32 c = 0; c < NR_CPUS; c++) {
		hv_vgic_init(&vgic[c], c, 0x80000000ULL | c, &hooks);
		peers[c] = &vgic[c];
	}
	hv_vgic_set_peers(peers, NR_CPUS);
	for (hv_u32 i = 0; i < FRAME_SLOTS + 4U; i++)
		frame[i] = i < FRAME_SLOTS ? take(in, 8) : GUARD;
}

static void check_frame(void)
{
	for (hv_u32 i = FRAME_SLOTS; i < FRAME_SLOTS + 4U; i++)
		if (frame[i] != GUARD)
			broken("a write past the saved register frame");
}

/* ── surfaces ─────────────────────────────────────────────────────── */

/* A trapped load or store: the decoder, then the dispatcher and the vGIC
 * regions registered as HAVEN registers them for CPU 0. */
static void fuzz_mmio(struct input *in)
{
	hv_mmio_reset();
	if (hv_mmio_register(0, GICD_BASE, HV_VGIC_GICD_SIZE, hv_vgic_gicd_access, &vgic[0]) != HV_OK ||
	    hv_mmio_register(0, GICR_BASE, HV_VGIC_GICR_SIZE, hv_vgic_gicr_access, &vgic[0]) != HV_OK ||
	    hv_mmio_register(0, GICR_BASE + HV_VGIC_GICR_SIZE, HV_VGIC_GICR_SIZE, hv_vgic_gicr_access,
			     &vgic[1]) != HV_OK)
		broken("registering the vGIC regions failed");
	for (hv_u32 op = 0; op < MAX_OPS && in->n > 0U; op++) {
		hv_mmio_access_t a;
		hv_u64 esr = take(in, 4);
		/* near the regions: below, inside, across the ends, above */
		hv_u64 ipa = GICD_BASE - 0x1000U + take(in, 4) % 0xC0000U;

		if (hv_mmio_decode(esr, &a) != 0)
			continue;
		if ((a.size != 1U && a.size != 2U && a.size != 4U && a.size != 8U) || a.reg > 31U)
			broken("the decoder gave an impossible access");
		(void)hv_mmio_emulate((hv_u32)take(in, 1) % NR_CPUS, ipa, &a, frame);
		check_frame();
	}
}

/* The distributor and redistributor registers, any offset and size. */
static void fuzz_vgic(struct input *in)
{
	for (hv_u32 op = 0; op < MAX_OPS && in->n > 0U; op++) {
		hv_u32 kind = (hv_u32)take(in, 1);
		struct hv_vgic *v = &vgic[kind % NR_CPUS];
		hv_u32 size = access_size(in);
		hv_u64 off = take(in, 4);
		hv_u64 val = take(in, 8);
		int write = (kind >> 1) & 1;

		if ((kind >> 2) % 3U == 0U)
			(void)hv_vgic_gicd_access(v, off % HV_VGIC_GICD_SIZE, size, write, &val);
		else if ((kind >> 2) % 3U == 1U)
			(void)hv_vgic_gicr_access(v, off % HV_VGIC_GICR_SIZE, size, write, &val);
		else
			(void)hv_vgic_sgi(v, val);
	}
}

static const hv_u32 psci_ids[] = {
	HV_PSCI_VERSION,       HV_PSCI_CPU_SUSPEND_32,	   HV_PSCI_CPU_SUSPEND_64,
	HV_PSCI_CPU_OFF,       HV_PSCI_CPU_ON_32,	   HV_PSCI_CPU_ON_64,
	HV_PSCI_AFFINITY_INFO_32, HV_PSCI_AFFINITY_INFO_64, HV_PSCI_MIGRATE_INFO_TYPE,
	HV_PSCI_MIGRATE_INFO_UP_CPU_32, HV_PSCI_MIGRATE_INFO_UP_CPU_64, HV_PSCI_SYSTEM_OFF,
	HV_PSCI_SYSTEM_RESET,  HV_PSCI_FEATURES,
};

static void check_vcpus(const struct hv_psci_vcpus *v, hv_u32 count)
{
	if (v->count != count)
		broken("PSCI changed the vCPU count");
	for (hv_u32 i = 0; i < count; i++)
		if (v->state[i] > HV_VCPU_ON_PENDING)
			broken("a vCPU state that is not ON, OFF or ON_PENDING");
}

/* PSCI calls from one vCPU of a partition with up to HV_PSCI_MAX_VCPUS. */
static void fuzz_psci(struct input *in)
{
	struct hv_psci_vcpus v;
	hv_u32 count = 1U + (hv_u32)take(in, 1) % HV_PSCI_MAX_VCPUS;

	memset(&v, 0, sizeof(v));
	v.count = count;
	for (hv_u32 i = 0; i < count; i++) {
		v.mpidr[i] = take(in, 1) & 1U ? take(in, 8) : (0x80000000ULL | i);
		v.state[i] = i == 0U ? HV_VCPU_ON : (hv_u32)take(in, 1) % 3U;
	}
	{
		hv_u32 table[8];

		for (hv_u32 i = 0; i < 8U; i++)
			table[i] = (hv_u32)take(in, 1) % 3U;
		if (hv_partition_peers(table, 8U, (hv_u32)take(in, 1) % 9U) & ~0xFFU)
			broken("partition peers outside the table");
	}
	for (hv_u32 op = 0; op < MAX_OPS && in->n > 0U; op++) {
		hv_u64 x[4], ret = 0;
		hv_u32 sel = (hv_u32)take(in, 1);
		hv_u32 index = HV_PSCI_MAX_VCPUS;
		hv_u32 before[HV_PSCI_MAX_VCPUS];
		hv_psci_action_t act;

		x[0] = sel < 0xF0U ? psci_ids[sel % (sizeof(psci_ids) / sizeof(psci_ids[0]))] : take(in, 8);
		for (int i = 1; i < 4; i++)
			x[i] = take(in, 1) & 1U ? v.mpidr[take(in, 1) % count] : take(in, 8);
		if (hv_psci_name((hv_u32)x[0]) == NULL)
			broken("a PSCI function without a name");
		memcpy(before, v.state, sizeof(before));
		act = hv_psci_call_vcpus(x, v.mpidr[take(in, 1) % count], &ret,
					 take(in, 1) & 1U ? &v : NULL, &index);
		check_vcpus(&v, count);
		if (act == HV_PSCI_START_VCPU) {
			if (index >= count || before[index] != HV_VCPU_OFF ||
			    v.state[index] != HV_VCPU_ON_PENDING)
				broken("CPU_ON started a vCPU that is not listed or was not off");
			v.state[index] = HV_VCPU_ON; /* as the caller does */
		}
	}
}

/* Trapped system register accesses (EC 0x18), ICC_SGI1R_EL1 included. */
static void fuzz_sysreg(struct input *in)
{
	/* the guest may have enabled SGIs (GICR_ISENABLER0) on either vCPU,
	 * and run as one vCPU (no peers) or as several */
	for (hv_u32 c = 0; c < NR_CPUS; c++) {
		hv_u64 en = take(in, 2);

		(void)hv_vgic_gicr_access(&vgic[c], 0x10000U + 0x0100U, 4, 1, &en);
	}
	if (take(in, 1) & 1U)
		hv_vgic_set_peers(NULL, 0);
	for (hv_u32 op = 0; op < MAX_OPS && in->n > 0U; op++) {
		hv_u64 esr = (0x18ULL << 26) | (1ULL << 25) | (take(in, 4) & 0x1FFFFFFULL);
		hv_u64 elr = take(in, 8);
		hv_u32 rt = (hv_u32)(esr >> 5) & 31U;

		frame[HV_FRAME_ELR] = elr;
		if (rt < 31U && (take(in, 1) & 1U))
			hv_frame_set(frame, rt, take(in, 8));
		hv_handle_sysreg_trap(esr, frame, (hv_u32)take(in, 1) % NR_CPUS);
		check_frame();
		if (frame[HV_FRAME_ELR] != elr + 4ULL)
			broken("a trapped system register access did not step over the instruction");
	}
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
	struct input in = {data, size};
	hv_u32 surface = (hv_u32)take(&in, 1) % 4U;

	setup(&in);
	if (surface == 0U)
		fuzz_mmio(&in);
	else if (surface == 1U)
		fuzz_vgic(&in);
	else if (surface == 2U)
		fuzz_psci(&in);
	else
		fuzz_sysreg(&in);
	hv_vgic_set_peers(NULL, 0);
	return 0;
}

#ifdef HAVEN_FUZZ_STANDALONE
/* The host test: the files named, else a fixed-seed series of inputs. */
static uint64_t next(uint64_t *s)
{
	*s ^= *s << 13;
	*s ^= *s >> 7;
	*s ^= *s << 17;
	return *s;
}

static int run_file(const char *path)
{
	static uint8_t buf[1U << 16];
	FILE *f = fopen(path, "rb");
	size_t n;

	if (!f) {
		perror(path);
		return 1;
	}
	n = fread(buf, 1, sizeof(buf), f);
	(void)fclose(f);
	return LLVMFuzzerTestOneInput(buf, n);
}

int main(int argc, char **argv)
{
	static uint8_t buf[2048];
	uint64_t seed = 0x48415645ULL; /* "HAVE" */
	unsigned runs = 20000U;
	const char *more = getenv("HAVEN_FUZZ_RUNS"); /* longer local runs */
	const char *other = getenv("HAVEN_FUZZ_SEED");

	if (more)
		runs = (unsigned)strtoul(more, NULL, 0);
	if (other)
		seed = strtoull(other, NULL, 0) | 1U;

	if (argc > 1) {
		for (int i = 1; i < argc; i++)
			if (run_file(argv[i]) != 0)
				return 1;
		(void)printf("fuzz_el2: %d files, no property broken\n", argc - 1);
		return 0;
	}
	for (unsigned r = 0; r < runs; r++) {
		size_t n = (size_t)(next(&seed) % sizeof(buf));

		for (size_t i = 0; i < n; i++)
			buf[i] = (uint8_t)next(&seed);
		buf[0] = (uint8_t)r; /* every surface in turn */
		(void)LLVMFuzzerTestOneInput(buf, n);
	}
	(void)printf("fuzz_el2: %u inputs over the four surfaces, no property broken\n", runs);
	return 0;
}
#endif
