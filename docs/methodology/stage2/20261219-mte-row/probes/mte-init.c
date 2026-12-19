// SPDX-License-Identifier: Apache-2.0
/*
 * /init of the MTE probe (20261219-mte-row, rows M1 to M4): reports what
 * Linux in partition A says about MTE and whether user-space tagging
 * works, then powers off (PSCI SYSTEM_OFF through HAVEN).
 *
 * One line, "MTE-PROBE: hwcap2_mte=H prctl=P mmap=M match=A mismatch=B":
 *   H        1 if AT_HWCAP2 has HWCAP2_MTE
 *   P        prctl(PR_SET_TAGGED_ADDR_CTRL) return (0 or -errno)
 *   M        ok, or -errno of mmap(PROT_MTE)
 *   A        child storing and loading through the granule's own tag:
 *            pass, or the signal and si_code that stopped it
 *   B        child storing through a different tag: SEGV_MTESERR expected
 *            when tag checks work, "no-fault" when the store went through
 *
 * Built static: aarch64-linux-gnu-gcc -static -O2 -march=armv8.5-a+memtag
 * (-DPROBE_USER_TEST: no mount and no power-off, to try it under
 * qemu-aarch64 user mode on a host)
 */
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/auxv.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef HWCAP2_MTE
#define HWCAP2_MTE (1UL << 18)
#endif
#ifndef PROT_MTE
#define PROT_MTE 0x20
#endif
#ifndef PR_SET_TAGGED_ADDR_CTRL
#define PR_SET_TAGGED_ADDR_CTRL 55
#define PR_TAGGED_ADDR_ENABLE (1UL << 0)
#endif
#ifndef PR_MTE_TCF_SYNC
#define PR_MTE_TCF_SYNC (1UL << 1)
#define PR_MTE_TAG_SHIFT 3
#endif
#ifndef SEGV_MTESERR
#define SEGV_MTESERR 9
#endif

static void on_segv(int sig, siginfo_t *si, void *uc)
{
	(void)sig;
	(void)uc;
	/* exit code: 100 + si_code, read by the parent */
	_exit(100 + si->si_code);
}

static uint8_t *with_tag(uint8_t *p, unsigned tag)
{
	return (uint8_t *)(((uintptr_t)p & ~(0xFUL << 56)) |
			   ((uintptr_t)(tag & 0xF) << 56));
}

/* Runs fn in a child; describes how it ended into out. */
static void in_child(int (*fn)(uint8_t *), uint8_t *p, char *out, size_t n)
{
	int st = 0;
	pid_t pid = fork();

	if (pid == 0) {
		struct sigaction sa;

		memset(&sa, 0, sizeof(sa));
		sa.sa_sigaction = on_segv;
		sa.sa_flags = SA_SIGINFO;
		sigaction(SIGSEGV, &sa, NULL);
		_exit(fn(p));
	}
	if (pid < 0 || waitpid(pid, &st, 0) < 0) {
		snprintf(out, n, "fork-failed");
		return;
	}
	if (WIFSIGNALED(st))
		snprintf(out, n, "signal-%d", WTERMSIG(st));
	else if (WEXITSTATUS(st) == 0)
		snprintf(out, n, "pass");
	else if (WEXITSTATUS(st) == 1)
		snprintf(out, n, "no-fault");
	else if (WEXITSTATUS(st) == 100 + SEGV_MTESERR)
		snprintf(out, n, "SEGV_MTESERR");
	else if (WEXITSTATUS(st) >= 100)
		snprintf(out, n, "SIGSEGV-code-%d", WEXITSTATUS(st) - 100);
	else
		snprintf(out, n, "exit-%d", WEXITSTATUS(st));
}

/* Tags the first granule with a random tag and uses it: 0 if it reads
 * back what it wrote. */
static int match(uint8_t *p)
{
	uint8_t *t;

	__asm__ volatile("irg %0, %1" : "=r"(t) : "r"(p));
	__asm__ volatile("stg %0, [%0]" : : "r"(t) : "memory");
	*(volatile uint8_t *)t = 42;
	return *(volatile uint8_t *)t == 42 ? 0 : 2;
}

/* The same, then stores through the next tag: returns 1 only if that
 * store was not stopped. */
static int mismatch(uint8_t *p)
{
	uint8_t *t, *u;
	uintptr_t tag;

	__asm__ volatile("irg %0, %1" : "=r"(t) : "r"(p));
	__asm__ volatile("stg %0, [%0]" : : "r"(t) : "memory");
	tag = ((uintptr_t)t >> 56) & 0xF;
	u = with_tag(p, (unsigned)((tag + 1U) & 0xF));
	if (u == t)
		return 3;
	*(volatile uint8_t *)u = 7;
	return 1;
}

int main(void)
{
	char a[32] = "-", b[32] = "-", m[32] = "-";
	unsigned long hw2 = getauxval(AT_HWCAP2);
	long pr;
	uint8_t *p;

#ifndef PROBE_USER_TEST
	mkdir("/proc", 0555);
	mount("proc", "/proc", "proc", 0, NULL);
#endif
	pr = prctl(PR_SET_TAGGED_ADDR_CTRL,
		   PR_TAGGED_ADDR_ENABLE | PR_MTE_TCF_SYNC |
			   (0xFFFEUL << PR_MTE_TAG_SHIFT),
		   0, 0, 0);
	if (pr < 0)
		pr = -errno;
	p = mmap(NULL, 4096, PROT_READ | PROT_WRITE | PROT_MTE,
		 MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (p == MAP_FAILED) {
		snprintf(m, sizeof(m), "%d", -errno);
	} else {
		snprintf(m, sizeof(m), "ok");
		if ((hw2 & HWCAP2_MTE) != 0 && pr == 0) {
			in_child(match, p, a, sizeof(a));
			in_child(mismatch, p, b, sizeof(b));
		}
	}
	printf("MTE-PROBE: hwcap2_mte=%d prctl=%ld mmap=%s match=%s mismatch=%s\n",
	       (hw2 & HWCAP2_MTE) != 0, pr, m, a, b);
	fflush(stdout);
#ifndef PROBE_USER_TEST
	sync();
	sleep(1); /* let the console drain (20261114-console-drain) */
	reboot(RB_POWER_OFF);
#endif
	return 0;
}
