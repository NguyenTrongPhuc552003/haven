#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows F2 to F4 of README.md: seeded set-up failures and a delay.

Usage: probe_failed.py REPO OUT VARIANT N
VARIANT, each a scratch copy (`git archive`) of HEAD, partition B on two
vCPUs:
  fail3-budget     CPU 3's budget start made to fail (F2)
  fail3-irq        CPU 3's interrupt replay made to fail (F3)
  delay-2s-parked  CPU 3 delayed 2 s before its replay, read back once it
                   has parked (F4)
Each is read back N times on cortex-a72 with B1's P5 command. For every
run: the UART lines about CPUs 2 and 3, the findings, and CPUs 2 and 3's
budget `active` and period. Writes OUT/runs.jsonl.
"""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

DEVICE = "virtio-rng-pci,disable-legacy=on,iommu_platform=on"
REPLAY = "\tif (hv_irq_cpu_online((uint32_t)cpu_id) != HV_OK)"  # B's path after the review
FAIL3 = "\tif (!hv_arch_budget_start((uint32_t)cpu_id, part_b_budget.budget_ns,"
PARK = "\thv_arch_set_cpu_partition(hv_arch_cpu_id(), 0U);"  # secondary_park (F4)
FAIL0 = ".budget_ns = 8000000ULL, /*  8 ms */"
BUDGET_SIZE, ACTIVE = 56, 40  # struct cpu_budget (arch/arm64/budget_hw.c); period at 0


def delay(us, at):
    return (at, "\t{ extern void hv_arch_delay_us(uint64_t);"
                f" if (index == 1) hv_arch_delay_us({us}U); }} /* probe */\n" + at)


VARIANTS = {
    "fail3-budget": ("HEAD", [(FAIL3, FAIL3.replace("if (!hv_arch", "if (index == 1 || !hv_arch"))]),
    "fail3-irq": ("HEAD", [(REPLAY, REPLAY.replace("if (hv_irq", "if (index == 1 || hv_irq"))]),
    "delay-2s-parked": ("HEAD", [delay(2000000, REPLAY),
                                  (PARK, PARK + "\n\t{ extern void hv_printk(const char *, ...);"
                                               " hv_printk(\"PROBE: CPU %u parked\\n\", hv_arch_cpu_id()); }")]),
}


def build(repo, ref, edits, out):
    src = tempfile.mkdtemp(prefix="ready-src-")
    subprocess.run(f"git -C {repo} archive {ref} | tar -x -C {src}", shell=True, check=True)
    p = os.path.join(src, "src/core/partition.c")
    s = open(p).read()
    for a, b in edits:
        assert s.count(a) == 1, f"{ref}: not once: {a!r}"
        s = s.replace(a, b)
    open(p, "w").write(s)
    b = os.path.join(out, "build")
    subprocess.run(["cmake", "--preset", "arm64-qemu", "-B", b, "-DHAVEN_BOOT_PROFILE=qemu-psci",
                    "-DHAVEN_PART_B_VCPUS=2"], cwd=src, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["cmake", "--build", b], cwd=src, check=True, stdout=subprocess.DEVNULL)
    return b


def main():
    repo, out, variant, n = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, os.path.join(repo, "tools/readback"))
    import readback  # noqa: E402
    ref, edits = VARIANTS[variant]
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", ref + "^{commit}"],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"{variant}: building {ref} = {commit}", flush=True)
    b = build(repo, ref, edits, out)
    nm = shutil.which("aarch64-linux-gnu-nm")
    budget = readback.symbol(nm, os.path.join(b, "haven.elf"), "hv_cpu_budget")
    grant = os.path.join(repo, "docs/methodology/stage2/20261128-partition-b-vcpus/grant-b2.json")
    with open(os.path.join(out, "runs.jsonl"), "w") as f:
        for i in range(n):
            o = os.path.join(out, f"run{i:02d}")
            rc = subprocess.run([sys.executable, os.path.join(repo, "tools/readback/readback.py"), b, grant, o,
                                 "--cpu", "cortex-a72", "--wait", "30" if variant == "delay-2s-parked" else "20",
                                 "--marker", "PROBE: CPU 3 parked" if variant == "delay-2s-parked" else "IRQ test done",
                                 "--device", DEVICE],
                                stdout=open(o + ".log", "w"), stderr=subprocess.STDOUT).returncode
            uart = open(os.path.join(o, "uart.log"), errors="replace").read() if os.path.exists(
                os.path.join(o, "uart.log")) else ""
            lines = [x.strip() for x in uart.splitlines()
                     if re.search(r"CPU [23] (ready|not ready|parked|failed its set-up)|budget start failed|partition B (started|not started)", x)]
            rep = {}
            if os.path.exists(os.path.join(o, "readback.json")):
                rep = json.load(open(os.path.join(o, "readback.json")))
            active, period = {}, {}
            img = os.path.join(o, "haven-image.bin")
            if os.path.exists(img):
                mem = open(img, "rb").read()
                for c in (2, 3):
                    active[c] = struct.unpack_from("<I", mem, budget + BUDGET_SIZE * c - readback.IMG_PA + ACTIVE)[0]
                    period[c] = struct.unpack_from("<Q", mem, budget + BUDGET_SIZE * c - readback.IMG_PA)[0]
                os.remove(img)
            row = {"variant": variant, "ref": ref, "commit": commit, "period": period, "run": i, "rc": rc, "trigger": rep.get("trigger"),
                   "probe_failure": rep.get("probe_failure"), "uart": lines, "active": active,
                   "findings": rep.get("findings", [])}
            f.write(json.dumps(row) + "\n")
            f.flush()
            print(f"{variant} {i:02d} rc={rc} active={active} period={period} uart={lines} "
                  f"ppi26={[s for s, _, _ in row['findings'] if s.endswith('PPI 26')]} "
                  f"findings={sorted({(s, c) for s, c, _ in row['findings']})}", flush=True)


if __name__ == "__main__":
    main()
