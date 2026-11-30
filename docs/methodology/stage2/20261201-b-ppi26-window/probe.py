#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""PPI 26 window probe (README.md, rows W1 to W4).

Usage: probe.py REPO OUT BUILD CPU N
BUILD is b2 (partition B with two vCPUs, HEAD) or f2 (the same with B1's
seeded fault F2: no timer route for vCPU 1). The build is made from
`git archive HEAD`, then read back N times on CPU (cortex-a72 or max) with
B1's P5 command. For every run: the findings, what triggered the read,
and hv_cpu_budget[c].active and .throttles for CPUs 2 and 3 from the HAVEN
image read-back saves. Writes OUT/runs.jsonl and prints one line per run.
"""
import json
import shutil
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEVICE = "virtio-rng-pci,disable-legacy=on,iommu_platform=on"  # the campaign's M6 device
F2_FROM = """	for (i = 1U; i < HAVEN_PART_B_VCPUS; ++i)
		part_b_vtimer_assign(PART_B_CPU_N(i));"""
F2_TO = "	(void)part_b_vtimer_assign; /* probe: B1's F2 */"
BUDGET_SIZE, ACTIVE, THROTTLES = 56, 40, 44  # struct cpu_budget (arch/arm64/budget_hw.c)


def build(repo, kind, out):
    src = tempfile.mkdtemp(prefix="ppi26-src-")
    subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
    if kind == "f2":
        p = os.path.join(src, "src/core/partition.c")
        s = open(p).read()
        assert s.count(F2_FROM) == 1, "F2's loop not found"
        open(p, "w").write(s.replace(F2_FROM, F2_TO))
    b = os.path.join(out, "build")
    subprocess.run(["cmake", "--preset", "arm64-qemu", "-B", b, "-DHAVEN_BOOT_PROFILE=qemu-psci",
                    "-DHAVEN_PART_B_VCPUS=2"], cwd=src, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["cmake", "--build", b], cwd=src, check=True, stdout=subprocess.DEVNULL)
    return b


def main():
    repo, out, kind, cpu, n = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4], int(sys.argv[5])
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, os.path.join(repo, "tools/readback"))
    import readback  # noqa: E402
    b = build(repo, kind, out)
    nm = shutil.which("aarch64-linux-gnu-nm") or shutil.which("aarch64-unknown-linux-gnu-nm")
    budget = readback.symbol(nm, os.path.join(b, "haven.elf"), "hv_cpu_budget")
    grant = os.path.join(repo, "docs/methodology/stage2/20261128-partition-b-vcpus/grant-b2.json")
    rows = []
    for i in range(n):
        o = os.path.join(out, f"run{i:02d}")
        rc = subprocess.run([sys.executable, os.path.join(repo, "tools/readback/readback.py"), b, grant, o,
                             "--cpu", cpu, "--wait", "20", "--marker", "IRQ test done", "--device", DEVICE],
                            stdout=open(o + ".log", "w"), stderr=subprocess.STDOUT).returncode
        rep = json.load(open(os.path.join(o, "readback.json")))
        img = open(os.path.join(o, "haven-image.bin"), "rb").read()
        bud = {}
        for c in (2, 3):
            off = budget + BUDGET_SIZE * c - readback.IMG_PA
            bud[c] = {"active": struct.unpack_from("<I", img, off + ACTIVE)[0],
                      "throttles": struct.unpack_from("<I", img, off + THROTTLES)[0]}
        ppi26 = sorted(int(s.split()[1]) for s, cls, _ in rep["findings"] if s.endswith("PPI 26"))
        row = {"build": kind, "cpu": cpu, "run": i, "rc": rc, "trigger": rep.get("trigger"),
               "ppi26_cpus": ppi26, "budget": bud, "findings": rep["findings"]}
        rows.append(row)
        print(f"{kind} {cpu} {i:02d} rc={rc} ppi26={ppi26} "
              + " ".join(f"CPU{c} active={v['active']} throttles={v['throttles']}" for c, v in bud.items()),
              flush=True)
        os.remove(os.path.join(o, "haven-image.bin"))  # 8 MiB each; the decoded values are kept
    with open(os.path.join(out, "runs.jsonl"), "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
