/* SPDX-License-Identifier: Apache-2.0 */
/*
 * crash-init.c - /init of partition A's Linux for the crash-containment
 * scene (README.md, W1 of APPLICATION-DIRECTION).
 *
 * 1. Prints "CRASH-INIT: up".
 * 2. Forks the baseline control loop: the same 1 kHz loop as partition B's,
 *    but as an ordinary Linux process (configuration C0). It sleeps 1 ms per
 *    period and prints "LOOP-LINUX beat N" every 500 periods.
 * 3. After CRASH_AFTER_S seconds, crashes the kernel through
 *    /proc/sysrq-trigger ("c": the kernel's own crash, sysrq_handle_crash),
 *    and if that is not possible, exits, which also panics the kernel
 *    ("Attempted to kill init").
 *
 * Freestanding (no libc): build with clang --target=aarch64-linux-gnu
 * -ffreestanding -nostdlib -static -fuse-ld=lld -Wl,-e,_start.
 * System call numbers: include/uapi/asm-generic/unistd.h.
 */

#define NR_MOUNT 40
#define NR_OPENAT 56
#define NR_WRITE 64
#define NR_EXIT 93
#define NR_NANOSLEEP 101
#define NR_CLONE 220
#define AT_FDCWD (-100)
#define O_WRONLY 1
#define SIGCHLD 17
#define CRASH_AFTER_S 8

static long sys5(long nr, long a, long b, long c, long d, long e)
{
	register long x8 __asm__("x8") = nr;
	register long x0 __asm__("x0") = a;
	register long x1 __asm__("x1") = b;
	register long x2 __asm__("x2") = c;
	register long x3 __asm__("x3") = d;
	register long x4 __asm__("x4") = e;

	__asm__ volatile("svc #0"
			 : "+r"(x0)
			 : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4)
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

static void say(const char *s)
{
	sys5(NR_WRITE, 1, (long)s, len(s), 0, 0);
}

static void sleep_ns(long ns)
{
	long ts[2] = {ns / 1000000000L, ns % 1000000000L};

	sys5(NR_NANOSLEEP, (long)ts, 0, 0, 0, 0);
}

/* "LOOP-LINUX beat N\n" in one write, so lines do not interleave. */
static void beat(unsigned long n)
{
	char buf[48] = "LOOP-LINUX beat ";
	char digits[24];
	long i = len(buf), k = 0;

	do {
		digits[k++] = (char)('0' + n % 10U);
		n /= 10U;
	} while (n != 0U);
	while (k > 0)
		buf[i++] = digits[--k];
	buf[i++] = '\n';
	sys5(NR_WRITE, 1, (long)buf, i, 0, 0);
}

static void loop_linux(void)
{
	unsigned long ticks = 0;

	for (;;) {
		sleep_ns(1000000L);
		if (++ticks % 500U == 0U)
			beat(ticks / 500U);
	}
}

void _start(void)
{
	long fd;

	say("CRASH-INIT: up\n");
	if (sys5(NR_CLONE, SIGCHLD, 0, 0, 0, 0) == 0)
		loop_linux();
	sleep_ns(CRASH_AFTER_S * 1000000000L);
	say("CRASH-INIT: crashing partition A\n");
	sleep_ns(100000000L); /* let the tty write the line before the panic */
	sys5(NR_MOUNT, (long)"proc", (long)"/proc", (long)"proc", 0, 0);
	fd = sys5(NR_OPENAT, AT_FDCWD, (long)"/proc/sysrq-trigger", O_WRONLY, 0, 0);
	if (fd >= 0)
		sys5(NR_WRITE, fd, (long)"c", 1, 0, 0);
	say("CRASH-INIT: no sysrq, exiting init\n");
	sys5(NR_EXIT, 1, 0, 0, 0, 0);
	for (;;)
		;
}
