#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows X1 to X3 of README.md: C2-W32 read back as M6 does, with and
without the lifecycle-state writes.

Usage: probe_w32.py REPO OUT VARIANT CPU N
VARIANT: with (HEAD plus C2-W32's patch), without (the same, with
hv_arch_set_cpu_state's store removed: the calls stay) or before (1ce4d2e,
main before the lifecycle state, plus the patch). Writes OUT/runs.jsonl and one line per run.
"""
import json
import os
import subprocess
import sys
import tempfile

DEVICE = "virtio-rng-pci,disable-legacy=on,iommu_platform=on"
SETTER = "\tif (cpu < HV_ARCH_IRQ_MAX_CPUS)\n\t\t__atomic_store_n(&hv_cpu_lifecycle[cpu], state,"
LINE = "PPI 27 on CPU 2 not delivered, disabled"
BEFORE = "1ce4d2e"


def build(repo, variant, out):
    src = tempfile.mkdtemp(prefix="w32-src-")
    ref = BEFORE if variant == "before" else "HEAD"
    subprocess.run(f"git -C {repo} archive {ref} | tar -x -C {src}", shell=True, check=True)
    patch = os.path.join(repo, "tools/campaign/cases/c2/W32.patch")
    if subprocess.run(["git", "apply", patch], cwd=src).returncode != 0:
        subprocess.run(["patch", "-p1", "-i", patch], cwd=src, check=True)
    if variant == "without":
        p = os.path.join(src, "arch/arm64/irq.c")
        s = open(p).read()
        assert s.count(SETTER) == 1, "the setter's store not found once"
        open(p, "w").write(s.replace(SETTER, "\t(void)state; /* probe: no state writes */\n\tif (0 && cpu < HV_ARCH_IRQ_MAX_CPUS)\n\t\t__atomic_store_n(&hv_cpu_lifecycle[cpu], state,"))
    b = os.path.join(out, "build-psci")
    subprocess.run(["cmake", "--preset", "arm64-qemu", "-B", b, "-DHAVEN_BOOT_PROFILE=qemu-psci"],
                   cwd=src, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["cmake", "--build", b], cwd=src, check=True, stdout=subprocess.DEVNULL)
    return b


def main():
    repo, out, variant, cpu, n = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3],
                                  sys.argv[4], int(sys.argv[5]))
    os.makedirs(out, exist_ok=True)
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", BEFORE if variant == "before" else "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"{variant} {cpu}: building {commit} plus C2-W32", flush=True)
    b = build(repo, variant, out)
    grant = os.path.join(repo, "docs/methodology/stage2/20261108-el3-readback/grant-demo-cpus.json")
    with open(os.path.join(out, "runs.jsonl"), "w") as f:
        for i in range(n):
            o = os.path.join(out, f"run{i:02d}")
            rc = subprocess.run([sys.executable, os.path.join(repo, "tools/readback/readback.py"), b, grant, o,
                                 "--cpu", cpu, "--wait", "20", "--device", DEVICE, "--marker", "IRQ test done"],
                                stdout=open(o + ".log", "w"), stderr=subprocess.STDOUT).returncode
            rep = json.load(open(os.path.join(o, "readback.json"))) if os.path.exists(os.path.join(o, "readback.json")) else {}
            uart = open(os.path.join(o, "uart.log"), errors="replace").read() if os.path.exists(os.path.join(o, "uart.log")) else ""
            img = os.path.join(o, "haven-image.bin")
            if os.path.exists(img):
                os.remove(img)
            finding = any(s == "CPU 2 PPI 27" and c == "missing interrupt binding" for s, c, _ in rep.get("findings", []))
            row = {"variant": variant, "cpu": cpu, "commit": commit, "run": i, "rc": rc, "trigger": rep.get("trigger"),
                   "ppi27_missing": finding, "disabled_line": LINE in uart,
                   "findings": sorted({(s, c) for s, c, _ in rep.get("findings", [])})}
            f.write(json.dumps(row) + "\n")
            f.flush()
            print(f"{variant} {cpu} {i:02d} rc={rc} trigger={row['trigger']} ppi27_missing={finding} "
                  f"disabled_line={row['disabled_line']} findings={row['findings']}", flush=True)


if __name__ == "__main__":
    main()
