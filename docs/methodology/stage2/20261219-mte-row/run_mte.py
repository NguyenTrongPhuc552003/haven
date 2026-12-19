#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows M1 to M4 of 20261219-mte-row: Linux (the pinned SDK kernel) in
partition A under HAVEN on QEMU's `max` CPU, with or without the machine's
tag memory (`mte=on`), /init being probes/mte-init.c.

Usage: run_mte.py HAVEN_REPO KDAL_SRC IMAGE OUT MTE VARIANT RUNS
MTE:     on | off   (QEMU virt's mte property)
VARIANT: head       HEAD as it is
         control    HEAD with the MTE row of src/core/boot_protocol.c
                    removed (HCR_EL2.ATA left 0), row M4
Prints per boot: the probe's line, Linux's MTE feature line, HAVEN's
trapped-register lines for GCR_EL1, RGSR_EL1, TFSR_EL1 and TFSRE0_EL1,
any "unhandled exception" line, and whether partition A stopped.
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

ROW = "\t\tout->hcr_set |= HV_HCR_ATA;\n"
MACHINE = "virt,virtualization=on,gic-version=3,iommu=smmuv3"


def key(op0, op1, crn, crm, op2):
    """The ISS bits that name a system register (sysreg_trap.c's key)."""
    return (op0 << 20) | (op2 << 17) | (op1 << 14) | (crn << 10) | (crm << 1)


MTE_REGS = {key(3, 0, 1, 0, 6): "GCR_EL1", key(3, 0, 1, 0, 5): "RGSR_EL1",
            key(3, 0, 5, 6, 0): "TFSR_EL1", key(3, 0, 5, 6, 1): "TFSRE0_EL1"}


def make_build(variant):
    def build(repo, out, log, n):
        src = tempfile.mkdtemp(prefix="mte-src-")
        subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
        if variant == "control":
            p = os.path.join(src, "src/core/boot_protocol.c")
            s = open(p).read()
            assert s.count(ROW) == 1, "the MTE row not found once"
            open(p, "w").write(s.replace(ROW, "\t\t(void)0; /* probe: ATA left 0 */\n"))
        with open(log, "w") as fh:
            subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                           f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} && cmake --build {out}",
                           shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
        shutil.rmtree(src)
        return out
    return build


def initramfs(ksrc, work):
    """WORK/initramfs.cpio with probes/mte-init.c as /init (KDAL's mkcpio.py
    wants a module: an empty file stands in)."""
    init, cpio, ko = (os.path.join(work, x) for x in ("init", "initramfs.cpio", "empty.ko"))
    subprocess.run(["aarch64-linux-gnu-gcc", "-static", "-O2", "-Wall", "-Wextra",
                    "-march=armv8.5-a+memtag", "-o", init,
                    os.path.join(HERE, "probes", "mte-init.c")], check=True)
    open(ko, "wb").close()
    subprocess.run([sys.executable, os.path.join(ksrc, "scripts/ci/mkcpio.py"), cpio, init, ko], check=True)
    return cpio


def mte_traps(text):
    names = []
    for m in re.finditer(r"trapped system register access ISS=0x([0-9a-f]+)", text):
        name = MTE_REGS.get(int(m.group(1), 16) & 0x3FFC1E)
        if name:
            names.append(name)
    return names


def main():
    repo, ksrc, image, out = (os.path.abspath(x) for x in sys.argv[1:5])
    mte, variant, runs = sys.argv[5], sys.argv[6], int(sys.argv[7])
    run_n.build = make_build(variant)
    machine = MACHINE + (",mte=on" if mte == "on" else "")
    orig = run_n.smp1.free_boot_cmd
    run_n.smp1.free_boot_cmd = lambda *a: [
        "max" if x == "cortex-a72" else machine if x == MACHINE else x for x in orig(*a)]
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="mte-")
    cpio = initramfs(ksrc, work)
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"mte={mte} {variant}: building {commit}", flush=True)
    d = os.path.join(out, "N2")
    os.makedirs(d, exist_ok=True)
    b, dtb = run_n.prepare(repo, cpio, 2, d, work)
    for i in range(runs):
        uart = os.path.join(d, f"uart{i:02d}.log")
        secs = run_n.boot(b, image, dtb, cpio, uart)
        t = open(uart, errors="replace").read() if os.path.exists(uart) else ""
        probe = re.findall(r"MTE-PROBE:[^\r\n]*", t)
        feat = re.findall(r"detected: Memory Tagging Extension[^\r\n]*", t)
        unhandled = re.findall(r"HAVEN: unhandled exception[^\r\n]*", t)
        stops = re.findall(r"HAVEN: partition \d stopped on CPUs[^\r\n]*", t)
        print(f"mte={mte} {variant} {i:02d} secs={secs} probe={probe[:1]} linux_mte={bool(feat)} "
              f"mte_traps={mte_traps(t)} unhandled={unhandled[:2]} stops={stops[:2]}", flush=True)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
