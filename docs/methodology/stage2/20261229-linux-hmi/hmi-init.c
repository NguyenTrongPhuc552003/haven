/* SPDX-License-Identifier: Apache-2.0 */
/*
 * hmi-init.c - /init of partition A's Linux for the HMI scene (README.md,
 * W6 of docs/architecture/cockpit-demo.md): Linux shows what the cluster in
 * partition B publishes in the shared page, then crashes.
 *
 * 1. Maps the shared page (IPA 0x7100_0000, read-only in A's stage 2)
 *    through /dev/mem, read-only.
 * 2. Waits up to 20 s for B's first record (B starts its loop after its
 *    own tests). Then ten times, 0.5 s apart, reads B's record with the sequence lock of
 *    tests/demos/guest_shared.h and prints
 *      "HMI: speed=S km/h ticks=T misses=M beat=B seq=Q"
 *    (the dashboard's gauge, here on the console).
 * 3. Maps the page again, writable, and stores one word past the record:
 *    HAVEN must deny it at stage 2; prints whether the word changed.
 * 4. Crashes the kernel through /proc/sysrq-trigger, as crash-init.c does,
 *    so the host can check that B goes on publishing.
 *
 * Freestanding (no libc), built like crash-init.c. System call numbers:
 * include/uapi/asm-generic/unistd.h; mmap flags: include/uapi/asm-generic/
 * mman-common.h and mman.h.
 */

#define NR_MOUNT 40
#define NR_OPENAT 56
#define NR_WRITE 64
#define NR_EXIT 93
#define NR_NANOSLEEP 101
#define NR_MMAP 222
#define AT_FDCWD (-100)
#define O_RDONLY 0
#define O_RDWR 2
#define O_SYNC 04010000
#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_SHARED 1
#define SHARED_A_IPA 0x71000000L
#define SHARED_MAGIC 0x48564e53U
#define POISON 0xBADC0DEU
#define READS 10

typedef unsigned int u32;

static long sys6(long nr, long a, long b, long c, long d, long e, long f)
{
	register long x8 __asm__("x8") = nr;
	register long x0 __asm__("x0") = a;
	register long x1 __asm__("x1") = b;
	register long x2 __asm__("x2") = c;
	register long x3 __asm__("x3") = d;
	register long x4 __asm__("x4") = e;
	register long x5 __asm__("x5") = f;

	__asm__ volatile("svc #0"
			 : "+r"(x0)
			 : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5)
			 : "memory");
	return x0;
}

static long len(const char *s)
{
	long n = 0;

	while (s[n])
		n++;
	return n;
}

static char line[160];
static long pos;

static void add(const char *s)
{
	while (*s && pos < (long)sizeof(line) - 1)
		line[pos++] = *s++;
}

static void add_u32(u32 v)
{
	char d[11];
	int k = 0;

	do {
		d[k++] = (char)('0' + v % 10U);
		v /= 10U;
	} while (v != 0U);
	while (k > 0 && pos < (long)sizeof(line) - 1)
		line[pos++] = d[--k];
}

static void flush(void)
{
	line[pos++] = '\n';
	sys6(NR_WRITE, 1, (long)line, pos, 0, 0, 0);
	pos = 0;
}

static void say(const char *s)
{
	sys6(NR_WRITE, 1, (long)s, len(s), 0, 0, 0);
}

static void sleep_ns(long ns)
{
	long ts[2] = {ns / 1000000000L, ns % 1000000000L};

	sys6(NR_NANOSLEEP, (long)ts, 0, 0, 0, 0, 0);
}

static volatile u32 *map(int writable)
{
	long fd = sys6(NR_OPENAT, AT_FDCWD, (long)"/dev/mem", (writable ? O_RDWR : O_RDONLY) | O_SYNC, 0, 0, 0);
	long p;

	if (fd < 0)
		return 0;
	p = sys6(NR_MMAP, 0, 0x1000, PROT_READ | (writable ? PROT_WRITE : 0), MAP_SHARED, fd, SHARED_A_IPA);
	return (p < 0 && p > -4096) ? 0 : (volatile u32 *)p;
}

/* One consistent copy (seq, magic, ticks, misses, beat, speed); 0 if none. */
static int read_record(volatile u32 *sh, u32 r[6])
{
	for (int tries = 0; tries < 1000; tries++) {
		u32 s1 = sh[1];

		if (s1 & 1U)
			continue;
		__asm__ volatile("dmb ishld" ::: "memory");
		r[1] = sh[0];
		r[2] = sh[2];
		r[3] = sh[3];
		r[4] = sh[4];
		r[5] = sh[5];
		__asm__ volatile("dmb ishld" ::: "memory");
		if (sh[1] == s1) {
			r[0] = s1;
			return 1;
		}
	}
	return 0;
}

void _start(void)
{
	volatile u32 *sh = map(0), *rw;
	u32 r[6];
	long fd;

	say("HMI: up\n");
	if (!sh) {
		say("HMI: cannot map the shared page\n");
	} else {
		/* Linux reaches /init before B's cluster loop starts (B runs
		 * its own tests first, about 4.5 s): wait up to 20 s for the
		 * first record, as an HMI waits for its cluster at power-on. */
		for (int w = 0; w < 80 && !(read_record(sh, r) && r[1] == SHARED_MAGIC); w++)
			sleep_ns(250000000L);
		say("HMI: cluster found\n");
		for (int i = 0; i < READS; i++) {
			if (read_record(sh, r) && r[1] == SHARED_MAGIC) {
				add("HMI: speed=");
				add_u32(r[5]);
				add(" km/h ticks=");
				add_u32(r[2]);
				add(" misses=");
				add_u32(r[3]);
				add(" beat=");
				add_u32(r[4]);
				add(" seq=");
				add_u32(r[0]);
				flush();
			} else {
				say("HMI: no record from the cluster\n");
			}
			sleep_ns(500000000L);
		}
		rw = map(1);
		if (!rw) {
			say("HMI: no writable mapping\n");
		} else {
			say("HMI: write attempted\n");
			rw[64] = POISON; /* 0x100 past the page's start, past the record */
			say(rw[64] == POISON ? "HMI: write took effect\n" : "HMI: write had no effect\n");
		}
	}
	say("HMI: crashing partition A\n");
	sleep_ns(100000000L);
	sys6(NR_MOUNT, (long)"proc", (long)"/proc", (long)"proc", 0, 0, 0);
	fd = sys6(NR_OPENAT, AT_FDCWD, (long)"/proc/sysrq-trigger", 1, 0, 0, 0);
	if (fd >= 0)
		sys6(NR_WRITE, fd, (long)"c", 1, 0, 0, 0);
	sys6(NR_EXIT, 1, 0, 0, 0, 0, 0);
	for (;;)
		;
}
