#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Row B5b of README.md: why campaign case N3-W1 (vCPU 2's virtual-timer
route left out) now boots Linux to KDAL's demand.

Usage: probe_w1.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT VARIANT RUNS
Builds a scratch copy with tools/campaign/cases/n3/W1.patch applied,
Linux on 3 vCPUs (run_n.py's free boot), cortex-a72:
  main         origin/main (before the change)
  fix          HEAD
  no-cnthctl   HEAD with CNTHCTL_EL2 left as reset (no write)
  no-mdcr      HEAD with MDCR_EL2 = 0 again (HPMN = 0)
Prints per boot: demand, the hot-plug lines and the stop line.
"""
import importlib.util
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

CNTHCTL = '\t__asm__ volatile("msr s3_4_c14_c1_0, %0" : : "r"((uint64_t)3U));\n'
MDCR = "\twrite_sysreg(mdcr_value(), mdcr_el2);\n"


def make_build(variant, repo):
    def build(_repo, out, log, n):
        src = tempfile.mkdtemp(prefix="w1-src-")
        ref = "origin/main" if variant == "main" else "HEAD"
        subprocess.run(f"git -C {repo} archive {ref} | tar -x -C {src}", shell=True, check=True)
        subprocess.run(["patch", "-p1", "-i", os.path.join(repo, "tools/campaign/cases/n3/W1.patch")],
                       cwd=src, check=True, stdout=subprocess.DEVNULL)
        cpu = os.path.join(src, "arch/arm64/cpu.c")
        s = open(cpu).read()
        if variant == "no-cnthctl":
            assert s.count(CNTHCTL) == 1
            s = s.replace(CNTHCTL, "\t/* probe: CNTHCTL_EL2 left as reset */\n")
        if variant == "no-mdcr":
            assert s.count(MDCR) == 1
            s = s.replace(MDCR, "\twrite_sysreg(0, mdcr_el2); /* probe */\n\t(void)mdcr_value;\n")
        open(cpu, "w").write(s)
        with open(log, "w") as fh:
            subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                           f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} && cmake --build {out}",
                           shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
        shutil.rmtree(src)
        return out
    return build


def main():
    repo, ksrc, image, ko, out = (os.path.abspath(x) for x in sys.argv[1:6])
    variant, runs = sys.argv[6], int(sys.argv[7])
    run_n.build = make_build(variant, repo)
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="w1-")
    cpio = run_n.initramfs(ksrc, ko, work)
    d = os.path.join(out, "N3")
    os.makedirs(d, exist_ok=True)
    b, dtb = run_n.prepare(repo, cpio, 3, d, work)
    for i in range(runs):
        uart = os.path.join(d, f"uart{i:02d}.log")
        secs = run_n.boot(b, image, dtb, cpio, uart)
        t = open(uart, errors="replace").read() if os.path.exists(uart) else ""
        hp = re.findall(r"HOTPLUG-[A-Z]+ [a-z]+|CPU\d+: failed to come online|timed out[^\n]{0,60}", t)
        print(f"{variant} {i:02d} secs={secs} demand={'KDAL-DEMAND-END' in t} hotplug={hp[:4]} "
              f"stop={'partition stopped by PSCI OFF' in t}", flush=True)
        for x in [x for x in t.splitlines() if re.search(r"CPU ?2|cpu2|timer|clock", x)][:6]:
            print(f"    | {x[:180]}", flush=True)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
