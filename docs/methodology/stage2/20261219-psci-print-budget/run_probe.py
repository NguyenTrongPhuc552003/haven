#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows F1 and F2 of 20261219-psci-print-budget: the flood probe
guest in partition A under HAVEN (qemu-psci profile, 2 vCPUs), as the
probes of 20261217-el2-core-fixes are run.

Usage: run_probe.py HAVEN_REPO OUT

Builds HAVEN_REPO, runs the probe once and counts HAVEN's PSCI lines:
full lines, summary lines, whether SYSTEM_OFF was printed.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SHOW = re.compile(r"PSCI (CPU_ON|CPU_OFF|PSCI_VERSION|VERSION|SYSTEM_OFF)|stopped|denied|panic")


def run(cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def build(repo, work):
    src = os.path.join(work, "haven")
    shutil.copytree(repo, src, ignore=shutil.ignore_patterns("build*", ".git"))
    b = os.path.join(work, "build")
    run(["cmake", "--preset", "arm64-qemu", "-S", src, "-B", b, "-DHAVEN_BOOT_PROFILE=qemu-psci",
         "-DHAVEN_PART_A_VCPUS=2", "-DHAVEN_PART_A_DTB_IPA=0x48000000"], stdout=subprocess.DEVNULL)
    run(["cmake", "--build", b], stdout=subprocess.DEVNULL)
    return b


def guest(work, control):
    o, e, bn = (os.path.join(work, "probe" + x) for x in (".o", ".elf", ".bin"))
    run(["aarch64-linux-gnu-as"] + (["--defsym", "EOI=1"] if control else []) +
        ["-o", o, os.path.join(HERE, "probes", "flood.S")])
    run(["aarch64-linux-gnu-ld", "-Ttext=0x40000000", "-o", e, o])
    run(["aarch64-linux-gnu-objcopy", "-O", "binary", e, bn])
    return bn


def boot(b, g, empty, uart, limit=40):
    cmd = ["qemu-system-aarch64", "-machine", "virt,virtualization=on,gic-version=3,iommu=smmuv3",
           "-cpu", "cortex-a72", "-smp", "4", "-m", "2G", "-display", "none", "-monitor", "none",
           "-nic", "none", "-serial", f"file:{uart}",
           "-device", f"loader,file={b}/haven.bin,addr=0x80000000,force-raw=on,cpu-num=0",
           "-device", f"loader,file={g},addr=0x80800000,force-raw=on",
           "-device", f"loader,file={empty},addr=0x88000000,force-raw=on",
           "-device", f"loader,file={b}/guest_b.bin,addr=0xA0800000,force-raw=on"]
    q = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + limit
    while time.time() < end:
        time.sleep(0.5)
        text = open(uart, errors="replace").read() if os.path.exists(uart) else ""
        if "SYSTEM_OFF" in text:
            time.sleep(0.5)
            break
    q.kill()
    q.wait()
    return open(uart, errors="replace").read()


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="floodprobe-")
    b = build(repo, work)
    empty = os.path.join(work, "empty.bin")
    with open(empty, "wb") as f:
        f.write(b"\0" * 64)
    g = guest(work, False)
    uart = os.path.join(out, "flood.log")
    t0 = time.time()
    text = boot(b, g, empty, uart, limit=120)
    lines = text.splitlines()
    full = [x for x in lines if "HAVEN: PSCI " in x and " fid=" in x]
    summary = [x for x in lines if "more calls not printed" in x]
    print(f"flood: {len(full)} full PSCI lines, {len(summary)} summary lines, "
          f"SYSTEM_OFF printed: {any('SYSTEM_OFF' in x for x in full)}, "
          f"UART {len(text)} bytes, {time.time() - t0:.1f} s to SYSTEM_OFF")
    for x in summary:
        print("   ", x.strip())
    shutil.rmtree(work)


if __name__ == "__main__":
    main()
