#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows B3 and B4 of README.md: Linux on 2 vCPUs (run_n.py's free boot)
with the EL1 boot protocol, per CPU setting.

Usage: probe_boot.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT CPU VARIANT RUNS
VARIANT: fix      HEAD as it is
         control  HEAD with HCR_EL2.API and APK forced to 0 (B4)
Prints per boot: KDAL's demand, HAVEN's "unhandled exception" and
partition-stop lines, and the trapped system-register lines for
SMPRI_EL1 and TPIDR2_EL0.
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

PAC = "\t\tout->hcr_set |= HV_HCR_APK | HV_HCR_API;\n"
SME_TRAPS = ("ISS=0x380504", "ISS=0x380505", "ISS=0x3af501")


def make_build(variant):
    def build(repo, out, log, n):
        src = tempfile.mkdtemp(prefix="boot-src-")
        subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
        if variant == "control":
            p = os.path.join(src, "src/core/boot_protocol.c")
            s = open(p).read()
            assert s.count(PAC) == 1, "the PAC row not found once"
            open(p, "w").write(s.replace(PAC, "\t\t(void)0; /* probe: API and APK left 0 */\n"))
        with open(log, "w") as fh:
            subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                           f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} && cmake --build {out}",
                           shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
        shutil.rmtree(src)
        return out
    return build


def main():
    repo, ksrc, image, ko, out = (os.path.abspath(x) for x in sys.argv[1:6])
    cpu, variant, runs = sys.argv[6], sys.argv[7], int(sys.argv[8])
    run_n.build = make_build(variant)
    orig = run_n.smp1.free_boot_cmd
    run_n.smp1.free_boot_cmd = lambda *a: [cpu if x == "cortex-a72" else x for x in orig(*a)]
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="boot-")
    cpio = run_n.initramfs(ksrc, ko, work)
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"cpu {cpu} {variant}: building {commit}", flush=True)
    d = os.path.join(out, "N2")
    os.makedirs(d, exist_ok=True)
    b, dtb = run_n.prepare(repo, cpio, 2, d, work)
    for i in range(runs):
        uart = os.path.join(d, f"uart{i:02d}.log")
        secs = run_n.boot(b, image, dtb, cpio, uart)
        t = open(uart, errors="replace").read() if os.path.exists(uart) else ""
        unhandled = re.findall(r"HAVEN: unhandled exception[^\n]*", t)
        stops = re.findall(r"HAVEN: partition \d stopped on CPUs[^\n]*", t)
        sme = sum(t.count(x) for x in SME_TRAPS)
        print(f"cpu {cpu} {variant} {i:02d} secs={secs} demand={'KDAL-DEMAND-END' in t} "
              f"unhandled={unhandled[:2]} stops={stops[:3]} sme_traps={sme}", flush=True)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
