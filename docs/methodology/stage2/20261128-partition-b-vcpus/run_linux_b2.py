#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Row P3 of README.md: Linux in partition A with 2 vCPUs beside partition B
with 2 vCPUs (qemu-virt, qemu-psci, -smp 4: A on CPUs 0 and 1, B on 2 and 3).

Usage: run_linux_b2.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT
The run of ../20261112-multi-vcpu-n/run_n.py for N = 2, with HAVEN built with
-DHAVEN_PART_B_VCPUS=2; the UART log is checked as
scripts/qemu/linux-partition-check.py checks N = 2, plus both of B's CPUs
started. Writes OUT/N2/uart.log. Exits 1 on a missing marker.
B's status records are not read here: this run has no memory read, only
the UART (row P3 says so).
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..", "..")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run_n = load("run_n", os.path.join(HERE, "..", "20261112-multi-vcpu-n", "run_n.py"))
lpc = load("lpc", os.path.join(ROOT, "scripts", "qemu", "linux-partition-check.py"))
B_MARKERS = ["CPU 2 ready, partition B started", "CPU 3 ready, partition B started"]


def build(repo, out, log, n):
    """run_n.build with partition B on two vCPUs."""
    src = tempfile.mkdtemp(prefix="linux-b2-src-")
    subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
    with open(log, "w") as fh:
        subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                       f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} "
                       f"-DHAVEN_PART_B_VCPUS=2 && cmake --build {out}",
                       shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
    shutil.rmtree(src)
    return out


def main():
    repo, ksrc, image, ko, out = (os.path.abspath(x) for x in sys.argv[1:6])
    run_n.build = build
    d = os.path.join(out, "N2")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    work = tempfile.mkdtemp(prefix="linux-b2-")
    cpio = run_n.initramfs(ksrc, ko, work)
    b, dtb = run_n.prepare(repo, cpio, 2, d, work)
    uart = os.path.join(d, "uart.log")
    secs = run_n.boot(b, image, dtb, cpio, uart)
    shutil.rmtree(work, ignore_errors=True)
    text = open(uart, errors="replace").read()
    bad = lpc.problems(text, 2) + [f"missing: {m}" for m in B_MARKERS if m not in text]
    print(f"A 2 vCPUs, B 2 vCPUs: free boot {secs} s")
    for line in bad:
        print(f"  {line}")
    if bad:
        print("FAIL")
        sys.exit(1)
    print(f"OK ({len(lpc.markers(2)) + len(B_MARKERS)} markers)")


if __name__ == "__main__":
    main()
