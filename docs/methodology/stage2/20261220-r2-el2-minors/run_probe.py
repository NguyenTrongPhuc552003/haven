#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows L1, L2, P1 and P2 of 20261220-r2-el2-minors: a probe guest in
partition A under HAVEN (qemu-psci profile, 2 vCPUs, cortex-a72), as the
probes of 20261219-impdef-trap are run.

Usage: run_probe.py HAVEN_REPO OUT PROBE [RUNS]
PROBE: impdef-many | psci-late (probes/PROBE.S)

Prints per run HAVEN's trapped-register lines, or its PSCI lines other
than PSCI_VERSION with the count of full PSCI_VERSION lines.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))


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


def guest(work, probe):
    o, e, bn = (os.path.join(work, "probe" + x) for x in (".o", ".elf", ".bin"))
    run(["aarch64-linux-gnu-as", "-o", o, os.path.join(HERE, "probes", probe + ".S")])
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
    probe = sys.argv[3]
    runs = int(sys.argv[4]) if len(sys.argv) > 4 else 3
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="r2probe-")
    b = build(repo, work)
    empty = os.path.join(work, "empty.bin")
    with open(empty, "wb") as f:
        f.write(b"\0" * 64)
    g = guest(work, probe)
    for i in range(runs):
        uart = os.path.join(out, f"{probe}{i:02d}.log")
        lines = [x.strip() for x in boot(b, g, empty, uart).splitlines()]
        if probe == "impdef-many":
            traps = [x for x in lines if "trapped system register access" in x]
            print(f"run {i:02d}: trapped lines: {len(traps)}")
            for x in traps:
                print("   ", x)
        else:
            ver = [x for x in lines if x.startswith("HAVEN: PSCI VERSION") or x.startswith("HAVEN: PSCI PSCI_VERSION")]
            other = [x for x in lines if x.startswith("HAVEN: PSCI") and x not in ver]
            print(f"run {i:02d}: full PSCI_VERSION lines: {len(ver)}")
            for x in other:
                print("   ", x)
    shutil.rmtree(work)


if __name__ == "__main__":
    main()
