#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows G1 to G4 of README.md: how much partition A's vCPUs wait on the one
lock of the emulated GIC (part_a_gic_lock) while Linux boots, runs KDAL's
tests and powers off.

Usage: probe_lock.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT RUNS
Builds a scratch copy of HEAD with the instrumentation below (never merged)
for N = 2 and N = 3, boots each RUNS times with run_n.py's free boot, and
writes OUT/runs.jsonl plus one line per run. The instrumentation counts,
per physical CPU, the lock's acquisitions, those that found it held, the
generic-timer ticks spent waiting and holding, and the ticks from the first
acquisition to the report, which HAVEN prints at the partition's stop
(PSCI SYSTEM_OFF), before CPU 0's stop line.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "run_n", os.path.join(HERE, "..", "20261112-multi-vcpu-n", "run_n.py"))
run_n = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_n)

P = "src/core/partition.c"
DECL = "static volatile uint32_t part_a_gic_lock;\n"
PROBE = DECL + r'''
/* probe (20261206-gic-lock): lock statistics per physical CPU */
#define PL_CPUS 8U
struct pl_stat {
	hv_u64 acq, contended, wait, wait_max, hold, hold_max, first;
};
static struct pl_stat pl[PL_CPUS];
static hv_u64 pl_t1[PL_CPUS];
static hv_u64 pl_now(void)
{
	hv_u64 t;
	__asm__ volatile("isb\n\tmrs %0, cntpct_el0" : "=r"(t));
	return t;
}
extern int hv_spin_trylock(volatile uint32_t *lock);
static void pl_lock(void)
{
	extern uint32_t hv_arch_cpu_id(void);
	uint32_t c = hv_arch_cpu_id() % PL_CPUS;
	hv_u64 t0 = pl_now(), t1;

	if (!hv_spin_trylock(&part_a_gic_lock)) {
		pl[c].contended++;
		hv_spin_lock(&part_a_gic_lock);
	}
	t1 = pl_now();
	if (pl[c].acq++ == 0U)
		pl[c].first = t0;
	pl[c].wait += t1 - t0;
	if (t1 - t0 > pl[c].wait_max)
		pl[c].wait_max = t1 - t0;
	pl_t1[c] = t1;
}
static void pl_unlock(void)
{
	extern uint32_t hv_arch_cpu_id(void);
	uint32_t c = hv_arch_cpu_id() % PL_CPUS;
	hv_u64 h = pl_now() - pl_t1[c];

	pl[c].hold += h;
	if (h > pl[c].hold_max)
		pl[c].hold_max = h;
	hv_spin_unlock(&part_a_gic_lock);
}
void pl_report(void)
{
	extern void hv_printk(const char *fmt, ...);
	hv_u64 f, now = pl_now();

	__asm__ volatile("mrs %0, cntfrq_el0" : "=r"(f));
	for (uint32_t c = 0U; c < PL_CPUS; c++)
		if (pl[c].acq != 0U)
			hv_printk("PROBE-LOCK cpu=%u acq=%llu contended=%llu wait=%llu wait_max=%llu hold=%llu hold_max=%llu span=%llu freq=%llu\n",
				  (unsigned)c, (unsigned long long)pl[c].acq,
				  (unsigned long long)pl[c].contended,
				  (unsigned long long)pl[c].wait,
				  (unsigned long long)pl[c].wait_max,
				  (unsigned long long)pl[c].hold,
				  (unsigned long long)pl[c].hold_max,
				  (unsigned long long)(now - pl[c].first),
				  (unsigned long long)f);
}
'''
STOP = "void hv_partition_stop_others(hv_u32 cpu)\n{\n"


def patch(src):
    p = os.path.join(src, P)
    s = open(p).read()
    for a in (DECL, STOP):
        assert s.count(a) == 1, f"not once: {a!r}"
    assert s.count("\thv_spin_lock(&part_a_gic_lock);\n") == 2
    assert s.count("\thv_spin_unlock(&part_a_gic_lock);\n") == 2
    s = s.replace(DECL, PROBE)
    s = s.replace("\thv_spin_lock(&part_a_gic_lock);\n\tr = ", "\tpl_lock();\n\tr = ")
    s = s.replace("\thv_spin_unlock(&part_a_gic_lock);\n\treturn r;", "\tpl_unlock();\n\treturn r;")
    s = s.replace("\thv_spin_unlock(&part_a_gic_lock);\n\t/* SMP3", "\tpl_unlock();\n\t/* SMP3")
    assert s.count("hv_spin_lock(&part_a_gic_lock)") == 1  # the one inside pl_lock
    s = s.replace(STOP, "void pl_report(void);\n" + STOP + "\tpl_report();\n")
    open(p, "w").write(s)


def build(repo, out, log, n):
    """run_n.build with the probe applied to the scratch copy."""
    src = tempfile.mkdtemp(prefix="lock-src-")
    subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
    patch(src)
    with open(log, "w") as fh:
        subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                       f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} && cmake --build {out}",
                       shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
    shutil.rmtree(src)
    return out


LINE = re.compile(r"PROBE-LOCK cpu=(\d+) acq=(\d+) contended=(\d+) wait=(\d+) wait_max=(\d+) "
                  r"hold=(\d+) hold_max=(\d+) span=(\d+) freq=(\d+)")


def main():
    repo, ksrc, image, ko, out = (os.path.abspath(x) for x in sys.argv[1:6])
    runs = int(sys.argv[6])
    run_n.build = build
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="lock-")
    cpio = run_n.initramfs(ksrc, ko, work)
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    with open(os.path.join(out, "runs.jsonl"), "w") as f:
        for n in (2, 3):
            d = os.path.join(out, f"N{n}")
            os.makedirs(d, exist_ok=True)
            b, dtb = run_n.prepare(repo, cpio, n, d, work)
            for i in range(runs):
                uart = os.path.join(d, f"uart{i:02d}.log")
                secs = run_n.boot(b, image, dtb, cpio, uart)
                t = open(uart, errors="replace").read()
                cpus = [dict(zip(("cpu", "acq", "contended", "wait", "wait_max", "hold", "hold_max",
                                  "span", "freq"), map(int, m.groups()))) for m in LINE.finditer(t)]
                row = {"commit": commit, "n": n, "run": i, "secs": secs, "cpus": cpus,
                       "demand": "KDAL-DEMAND-END" in t, "stop": "partition stopped by PSCI OFF" in t}
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(f"N={n} {i:02d} secs={secs} demand={row['demand']} stop={row['stop']} "
                      + " ".join(f"[cpu{c['cpu']} acq={c['acq']} cont={c['contended']} wait={c['wait']} "
                                 f"wmax={c['wait_max']} hold={c['hold']} hmax={c['hold_max']} "
                                 f"span={c['span']} f={c['freq']}]" for c in cpus), flush=True)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
