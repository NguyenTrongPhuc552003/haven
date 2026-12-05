#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows C3 to C5 of README.md: CPU states under seeded events.

Usage: probe_state.py REPO OUT VARIANT N [READBACK_V21A_DIR]
VARIANT, each a scratch copy (`git archive`) of HEAD, partition B on two
vCPUs (CPUs 2 and 3), cortex-a72, B1's P5 command:
  b2               no seed: B1's two-vCPU baseline (C2)
  fail3-budget     CPU 3's budget start made to fail (C3)
  fail3-irq        CPU 3's interrupt replay made to fail (C3)
  delay-2s-parked  CPU 3 delayed 2 s before its replay, parked after ABORT (C3)
  stop2            CPU 2's first physical interrupt carries a stop request:
                   the stop path of take_requests (C4)
  halt2            CPU 2 calls hv_panic at its first budget expiry (C5)
Each run reads back with HEAD's read-back (v22); with READBACK_V21A_DIR,
halt2 also reads back with that read-back on the same build. Writes
OUT/runs.jsonl and one line per run.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

DEVICE = "virtio-rng-pci,disable-legacy=on,iommu_platform=on"
P = "src/core/partition.c"
REPLAY = "\tif (hv_irq_cpu_online((uint32_t)cpu_id) != HV_OK)"
FAIL3 = "\tif (!hv_arch_budget_start((uint32_t)cpu_id, part_b_budget.budget_ns,"
PARK = "\thv_arch_set_cpu_state(HV_CPU_STATE_PARKED);"
IRQ = "\t/* Requests left over (no free list register last time). */"
EXPIRED = "\t/* The level-sensitive timer output drops once IMASK is set. */"


def delay(us, at):
    return (at, "\t{ extern void hv_arch_delay_us(uint64_t);"
                f" if (index == 1) hv_arch_delay_us({us}U); }} /* probe */\n" + at)


VARIANTS = {
    "b2": ([], "IRQ test done", 20),  # B1's two-vCPU baseline, no seed (C2)
    "fail3-budget": ([(P, FAIL3, FAIL3.replace("if (!hv_arch", "if (index == 1 || !hv_arch"))], "IRQ test done", 20),
    "fail3-irq": ([(P, REPLAY, REPLAY.replace("if (hv_irq", "if (index == 1 || hv_irq"))], "IRQ test done", 20),
    "delay-2s-parked": ([(P,) + delay(2000000, REPLAY),
                         (P, PARK, PARK + "\n\t{ extern void hv_printk(const char *, ...);"
                                          " hv_printk(\"PROBE: CPU %u parked\\n\", hv_arch_cpu_id()); }")],
                        "PROBE: CPU 3 parked", 30),
    "stop2": ([("arch/arm64/irq.c", IRQ, "\tif (hv_arch_cpu_id() == 2U) /* probe */\n"
                "\t\t__atomic_fetch_or(&cpu_requests[2], HV_REQ_STOP, __ATOMIC_RELEASE);\n" + IRQ)],
              "CPU 2 parked", 20),
    "halt2": ([("arch/arm64/budget_hw.c", EXPIRED, "\tif (cpu == 2U) { /* probe */\n"
                "\t\textern void hv_panic(const char *msg);\n\t\thv_panic(\"PROBE: CPU 2 halted\");\n\t}\n" + EXPIRED)],
              "PROBE: CPU 2 halted", 20),
}


def build(repo, edits, out):
    src = tempfile.mkdtemp(prefix="state-src-")
    subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
    for path, a, b in edits:
        p = os.path.join(src, path)
        s = open(p).read()
        assert s.count(a) == 1, f"{path}: not once: {a!r}"
        open(p, "w").write(s.replace(a, b))
    b = os.path.join(out, "build")
    subprocess.run(["cmake", "--preset", "arm64-qemu", "-B", b, "-DHAVEN_BOOT_PROFILE=qemu-psci",
                    "-DHAVEN_PART_B_VCPUS=2"], cwd=src, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["cmake", "--build", b], cwd=src, check=True, stdout=subprocess.DEVNULL)
    return b


def read_back(readback_py, b, grant, o, marker, wait):
    rc = subprocess.run([sys.executable, readback_py, b, grant, o, "--cpu", "cortex-a72", "--wait", str(wait),
                         "--marker", marker, "--device", DEVICE],
                        stdout=open(o + ".log", "w"), stderr=subprocess.STDOUT).returncode
    rep = json.load(open(os.path.join(o, "readback.json"))) if os.path.exists(os.path.join(o, "readback.json")) else {}
    img = os.path.join(o, "haven-image.bin")
    if os.path.exists(img):
        os.remove(img)
    uart = open(os.path.join(o, "uart.log"), errors="replace").read() if os.path.exists(
        os.path.join(o, "uart.log")) else ""
    return rc, rep, uart


def main():
    repo, out, variant, n = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    old = os.path.abspath(sys.argv[5]) if len(sys.argv) > 5 else None
    os.makedirs(out, exist_ok=True)
    edits, marker, wait = VARIANTS[variant]
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"{variant}: building HEAD = {commit}", flush=True)
    b = build(repo, edits, out)
    if not shutil.which("aarch64-linux-gnu-nm"):
        raise SystemExit("aarch64-linux-gnu-nm missing")
    grant = os.path.join(repo, "docs/methodology/stage2/20261128-partition-b-vcpus/grant-b2.json")
    with open(os.path.join(out, "runs.jsonl"), "w") as f:
        for i in range(n):
            o = os.path.join(out, f"run{i:02d}")
            rc, rep, uart = read_back(os.path.join(repo, "tools/readback/readback.py"), b, grant, o, marker, wait)
            lines = [x.strip() for x in uart.splitlines()
                     if re.search(r"CPU [23] (ready|not ready|parked|failed its set-up)|PROBE|PANIC|partition B (started|not started)", x)]
            row = {"variant": variant, "commit": commit, "run": i, "rc": rc, "trigger": rep.get("trigger"),
                   "states": rep.get("cpu_states"), "uart": lines, "findings": rep.get("findings", [])}
            if old and variant == "halt2":
                rc21, rep21, _ = read_back(os.path.join(old, "readback.py"), b, grant, o + "-v21a", marker, wait)
                row["v21a"] = {"rc": rc21, "trigger": rep21.get("trigger"), "findings": rep21.get("findings", [])}
            f.write(json.dumps(row) + "\n")
            f.flush()
            line = (f"{variant} {i:02d} rc={rc} trigger={row['trigger']} states={row['states']} uart={lines} "
                    f"findings={sorted({(s, c) for s, c, _ in row['findings']})}")
            if "v21a" in row:
                line += (f" v21a: rc={row['v21a']['rc']} trigger={row['v21a']['trigger']} "
                         f"findings={sorted({(s, c) for s, c, _ in row['v21a']['findings']})}")
            print(line, flush=True)


if __name__ == "__main__":
    main()
