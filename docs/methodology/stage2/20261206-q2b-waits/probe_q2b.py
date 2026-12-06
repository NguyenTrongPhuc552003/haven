#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows Y1 to Y5 of README.md: how often a hardware interrupt finds no free
list register with two LRs, before and after the LR change, on one runner.

Usage: probe_q2b.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT VARIANT CPU RUNS
VARIANT:
  before  f7ccbc0 (main before haven #227) with ../20261124-lr-overflow/e0/probe.patch:
          counts hardware interrupts with no free LR ("hw-no-lr")
  after   HEAD with the classification below: each wait is "full" (no LR
          Invalid) or "copy" (the same vINTID already in an LR), and the
          vINTIDs in the LRs at the last full wait
Both: -DHAVEN_TEST_LRS=2, Linux on 2 vCPUs (run_n.py's free boot), QEMU CPU
model CPU (cortex-a72 or max). Writes OUT/runs.jsonl and one line per boot.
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


def load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "..", *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


run_n = load("run_n", "20261112-multi-vcpu-n", "run_n.py")
E0 = os.path.join(HERE, "..", "20261124-lr-overflow", "e0", "probe.patch")
BEFORE = "f7ccbc0"

WAIT = """	lr_waited[here]++;
	lr_uie(here, 0U);
	return 1;
}
"""
CLASSIFY = """	lr_waited[here]++;
	q2b_classify(here, intid);
	lr_uie(here, 0U);
	return 1;
}
"""
HELPER_AT = "/* A hardware interrupt with no free LR: 1 if it now waits"
ARRAYS_AT = "static uint32_t lr_waited[HV_ARCH_IRQ_MAX_CPUS];\n"
ARRAYS = ARRAYS_AT + """/* probe (20261206-q2b-waits): why a hardware interrupt waited */
static uint32_t q2b_full[HV_ARCH_IRQ_MAX_CPUS], q2b_copy[HV_ARCH_IRQ_MAX_CPUS],
	q2b_other[HV_ARCH_IRQ_MAX_CPUS], q2b_intid[HV_ARCH_IRQ_MAX_CPUS],
	q2b_lr0[HV_ARCH_IRQ_MAX_CPUS], q2b_lr1[HV_ARCH_IRQ_MAX_CPUS];
"""
HELPER = """static void q2b_classify(uint32_t here, uint32_t intid)
{
	uint64_t lrs[16];
	unsigned int n = nr_lrs(), used = 0U, copy = 0U;

	read_lrs(lrs, n);
	for (unsigned int i = 0; i < n; i++) {
		if ((lrs[i] & HV_LR_STATE_MASK) == HV_LR_STATE_INVALID)
			continue;
		used++;
		if ((lrs[i] & 0x3FFULL) == intid)
			copy = 1U;
	}
	if (copy)
		q2b_copy[here]++;
	else if (used == n) {
		q2b_full[here]++;
		q2b_intid[here] = intid;
		q2b_lr0[here] = (uint32_t)(lrs[0] & 0x3FFULL) |
				(uint32_t)((lrs[0] >> 62) << 16);
		q2b_lr1[here] = n > 1U ? ((uint32_t)(lrs[1] & 0x3FFULL) |
					  (uint32_t)((lrs[1] >> 62) << 16)) :
					 0U;
	} else
		q2b_other[here]++;
}

"""
REPORT = """	if (lr_waited[cpu] != 0U || lr_made_pa[cpu] != 0U)
		hv_printk("HAVEN: list registers on CPU %u: %u waited, %u "
"""
REPORT_NEW = """	hv_printk("Q2B CPU %u full %u copy %u other %u last 0x%x lr0 0x%x lr1 0x%x\\n",
		  (unsigned)cpu, (unsigned)q2b_full[cpu], (unsigned)q2b_copy[cpu],
		  (unsigned)q2b_other[cpu], (unsigned)q2b_intid[cpu],
		  (unsigned)q2b_lr0[cpu], (unsigned)q2b_lr1[cpu]);
""" + REPORT


def patch_after(src):
    p = os.path.join(src, "arch/arm64/irq.c")
    s = open(p).read()
    for a in (WAIT, HELPER_AT, REPORT, ARRAYS_AT):
        assert s.count(a) == 1, f"not once: {a[:50]!r}"
    s = s.replace(ARRAYS_AT, ARRAYS).replace(WAIT, CLASSIFY).replace(HELPER_AT, HELPER + HELPER_AT)
    s = s.replace(REPORT, REPORT_NEW)
    open(p, "w").write(s)


def make_build(variant):
    def build(repo, out, log, n):
        src = tempfile.mkdtemp(prefix="q2b-src-")
        ref = BEFORE if variant == "before" else "HEAD"
        subprocess.run(f"git -C {repo} archive {ref} | tar -x -C {src}", shell=True, check=True)
        if variant == "before":
            subprocess.run(["patch", "-p1", "-i", E0], cwd=src, check=True, stdout=subprocess.DEVNULL)
        else:
            patch_after(src)
        with open(log, "w") as fh:
            subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                           f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} -DHAVEN_TEST_LRS=2 "
                           f"&& cmake --build {out}", shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
        shutil.rmtree(src)
        return out
    return build


def count(t, variant):
    """Per CPU: the waits that found every LR used ("full"), and the rest."""
    cpus = {}
    if variant == "before":
        for m in re.finditer(r"E0 CPU (\d+) LRs (\d+) dup-pending (\d+) dup-active (\d+) hw-no-lr (\d+)", t):
            cpus[int(m.group(1))] = {"lrs": int(m.group(2)), "full": int(m.group(5)),
                                     "dup_active": int(m.group(4))}
    else:
        for m in re.finditer(r"Q2B CPU (\d+) full (\d+) copy (\d+) other (\d+) last (0x\w+) lr0 (0x\w+) lr1 (0x\w+)", t):
            cpus[int(m.group(1))] = {"full": int(m.group(2)), "copy": int(m.group(3)), "other": int(m.group(4)),
                                     "last": m.group(5), "lr0": m.group(6), "lr1": m.group(7)}
    return cpus


def main():
    repo, ksrc, image, ko, out = (os.path.abspath(x) for x in sys.argv[1:6])
    variant, cpu, runs = sys.argv[6], sys.argv[7], int(sys.argv[8])
    run_n.build = make_build(variant)
    smp1 = run_n.smp1
    orig = smp1.free_boot_cmd
    smp1.free_boot_cmd = lambda *a: [cpu if x == "cortex-a72" else x for x in orig(*a)]
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="q2b-")
    cpio = run_n.initramfs(ksrc, ko, work)
    ref = BEFORE if variant == "before" else "HEAD"
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", ref],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"{variant} {cpu}: building {commit}", flush=True)
    d = os.path.join(out, "N2")
    os.makedirs(d, exist_ok=True)
    b, dtb = run_n.prepare(repo, cpio, 2, d, work)
    with open(os.path.join(out, "runs.jsonl"), "w") as f:
        for i in range(runs):
            uart = os.path.join(d, f"uart{i:02d}.log")
            secs = run_n.boot(b, image, dtb, cpio, uart)
            t = open(uart, errors="replace").read()
            cpus = count(t, variant)
            row = {"variant": variant, "cpu_model": cpu, "commit": commit, "run": i, "secs": secs,
                   "demand": "KDAL-DEMAND-END" in t, "not_delivered": re.findall(r"PPI \d+ on CPU \d+ not delivered", t),
                   "cpus": cpus}
            if len(cpus) < 2:
                print(f"FAIL: run {i} has counts for {len(cpus)} CPUs", flush=True)
            f.write(json.dumps(row) + "\n")
            f.flush()
            print(f"{variant} {cpu} {i:02d} secs={secs} demand={row['demand']} "
                  f"not_delivered={row['not_delivered']} cpus={json.dumps(cpus, sort_keys=True)}", flush=True)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
