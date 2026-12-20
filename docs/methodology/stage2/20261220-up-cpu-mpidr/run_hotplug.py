#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows U1 to U3 of 20261220-up-cpu-mpidr: Linux (the pinned SDK kernel)
in partition A under HAVEN, 2 vCPUs, cortex-a72, /init being
probes/hotplug-init.c (CPU 1 off and on, then CPU 0 off).

Usage: run_hotplug.py HAVEN_REPO KDAL_SRC IMAGE OUT VARIANT RUNS
VARIANT: head       HEAD as it is
         control    HEAD with MIGRATE_INFO_UP_CPU answering vCPU 0's
                    MPIDR unmasked (RES1 bit 31 set), row U3
Prints per boot: the PSCI-LOG and HOTPLUG-PROBE lines, any kernel BUG,
"Kernel panic" or HAVEN "unhandled exception" line, and HAVEN's stop line.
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

ROW = "\t\t*ret = v->mpidr[0] & HV_PSCI_MPIDR_AFF_MASK;\n"


def make_build(variant):
    def build(repo, out, log, n):
        src = tempfile.mkdtemp(prefix="hp-src-")
        subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
        if variant == "control":
            p = os.path.join(src, "src/core/exc/psci.c")
            s = open(p).read()
            assert s.count(ROW) == 1, "the masked answer not found once"
            open(p, "w").write(s.replace(ROW, "\t\t*ret = v->mpidr[0]; /* probe: unmasked */\n"))
        with open(log, "w") as fh:
            subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                           f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} && cmake --build {out}",
                           shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
        shutil.rmtree(src)
        return out
    return build


def initramfs(ksrc, work):
    """WORK/initramfs.cpio with probes/hotplug-init.c as /init (KDAL's
    mkcpio.py wants a module: an empty file stands in)."""
    init, cpio, ko = (os.path.join(work, x) for x in ("init", "initramfs.cpio", "empty.ko"))
    subprocess.run(["aarch64-linux-gnu-gcc", "-static", "-O2", "-Wall", "-Wextra", "-o", init,
                    os.path.join(HERE, "probes", "hotplug-init.c")], check=True)
    open(ko, "wb").close()
    subprocess.run([sys.executable, os.path.join(ksrc, "scripts/ci/mkcpio.py"), cpio, init, ko], check=True)
    return cpio


def main():
    repo, ksrc, image, out = (os.path.abspath(x) for x in sys.argv[1:5])
    variant, runs = sys.argv[5], int(sys.argv[6])
    run_n.build = make_build(variant)
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="hp-")
    cpio = initramfs(ksrc, work)
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"{variant}: building {commit}", flush=True)
    d = os.path.join(out, "N2")
    os.makedirs(d, exist_ok=True)
    b, dtb = run_n.prepare(repo, cpio, 2, d, work)
    for i in range(runs):
        uart = os.path.join(d, f"uart{i:02d}.log")
        secs = run_n.boot(b, image, dtb, cpio, uart)
        t = open(uart, errors="replace").read() if os.path.exists(uart) else ""
        psci = re.findall(r"PSCI-LOG:[^\r\n]*", t)
        probe = re.findall(r"HOTPLUG-PROBE:[^\r\n]*", t)
        crash = re.findall(r"(?:kernel BUG|Kernel panic|Internal error|HAVEN: unhandled exception)[^\r\n]*", t)
        stops = re.findall(r"HAVEN: partition \d stopped on CPUs[^\r\n]*", t)
        print(f"{variant} {i:02d} secs={secs} psci={psci} probe={probe[:1]} crash={crash[:3]} stops={stops[:2]}",
              flush=True)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
