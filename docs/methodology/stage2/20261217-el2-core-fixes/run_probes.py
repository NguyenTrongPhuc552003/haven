#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows C1 and C2 of 20261217-el2-core-fixes: two bare-metal partition A
guests under HAVEN (qemu-psci profile, partition A with 2 vCPUs).

Usage: run_probes.py HAVEN_REPO OUT [--uart-delay]

--uart-delay builds a copy of HAVEN with a 5.2 ms delay before the
"CPU n ready, partition A vCPU n started" line: the time that line takes
at 115200 baud on a real UART. QEMU's UART takes no time, so without it
the race of row C1 cannot happen on QEMU (the review's negative control).
Each probe runs three times; the lines that carry the results are printed.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROBES = ("off-after-start", "vcpu0-off")
DELAY_AT = '\thv_printk("HAVEN: CPU %u ready, partition A vCPU %u started at IPA "'
SHOW = re.compile(r"PSCI (CPU_ON|CPU_OFF|AFFINITY_INFO|MIGRATE)|switched off|not switched off"
                  r"|did not stop|partition 1 stopped on CPUs|vCPU 0 .*denied")


def run(cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def build(repo, work, delay):
    src = os.path.join(work, "haven")
    shutil.copytree(repo, src, ignore=shutil.ignore_patterns("build*", ".git"))
    if delay:
        p = os.path.join(src, "src/core/partition.c")
        s = open(p).read()
        assert s.count(DELAY_AT) == 1, "delay anchor not found"
        open(p, "w").write(s.replace(DELAY_AT, "\thv_arch_delay_us(5200); /* probe */\n" + DELAY_AT))
    b = os.path.join(work, "build")
    run(["cmake", "--preset", "arm64-qemu", "-S", src, "-B", b, "-DHAVEN_BOOT_PROFILE=qemu-psci",
         "-DHAVEN_PART_A_VCPUS=2", "-DHAVEN_PART_A_DTB_IPA=0x48000000"], stdout=subprocess.DEVNULL)
    run(["cmake", "--build", b], stdout=subprocess.DEVNULL)
    return b


def guest(name, work):
    o, e, bn = (os.path.join(work, name + x) for x in (".o", ".elf", ".bin"))
    run(["aarch64-linux-gnu-as", "-o", o, os.path.join(HERE, "probes", name + ".S")])
    run(["aarch64-linux-gnu-ld", "-Ttext=0x40000000", "-o", e, o])
    run(["aarch64-linux-gnu-objcopy", "-O", "binary", e, bn])
    return bn


def boot(b, g, empty, uart, limit=30):
    cmd = ["qemu-system-aarch64", "-machine", "virt,virtualization=on,gic-version=3,iommu=smmuv3",
           "-cpu", "cortex-a72", "-smp", "4", "-m", "2G", "-display", "none", "-monitor", "none",
           "-nic", "none", "-serial", f"file:{uart}",
           "-device", f"loader,file={b}/haven.bin,addr=0x80000000,force-raw=on,cpu-num=0",
           "-device", f"loader,file={g},addr=0x80800000,force-raw=on",
           "-device", f"loader,file={empty},addr=0x88000000,force-raw=on",
           "-device", f"loader,file={b}/guest_b.bin,addr=0xA0800000,force-raw=on"]
    q = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + limit
    text = ""
    while time.time() < end:
        time.sleep(0.5)
        text = open(uart, errors="replace").read() if os.path.exists(uart) else ""
        if "partition 1 stopped on CPUs" in text and "partition stopped by PSCI OFF" in text:
            break
    q.kill()
    q.wait()
    return open(uart, errors="replace").read()


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    delay = "--uart-delay" in sys.argv[3:]
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="el2probe-")
    b = build(repo, work, delay)
    empty = os.path.join(work, "empty.bin")
    open(empty, "wb").write(b"\0" * 64)
    for name in PROBES:
        g = guest(name, work)
        for r in range(1, 4):
            uart = os.path.join(out, f"{name}-{'delay' if delay else 'nodelay'}-r{r}.log")
            text = boot(b, g, empty, uart)
            print(f"== {name} {'with' if delay else 'without'} UART delay, run {r}")
            for line in text.splitlines():
                if SHOW.search(line):
                    print("   ", line.strip())
    shutil.rmtree(work)


if __name__ == "__main__":
    main()
