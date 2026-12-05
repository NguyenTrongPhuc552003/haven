#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows P2 to P5 of README.md: a stop on one of B's two vCPUs.

Usage: probe_stop.py REPO OUT VARIANT N
VARIANT, each a scratch copy (`git archive`) with a seed in guest B after
its stage 5, partition B on two vCPUs (CPUs 2 and 3), qemu-psci,
cortex-a72, read back with the copy's read-back (v22) at a time limit:
  off1       HEAD; vCPU 1 calls PSCI SYSTEM_OFF (P2)
  abort0     HEAD; vCPU 0 jumps to IPA 0x40000000, outside B's stage 2 (P3)
  off-both   HEAD; both vCPUs call SYSTEM_OFF once the virtual counter
             passes 6 s (P4)
  off1-main  off1 on the merge base with origin/main, before the change (P5)
  abort0-early     v2; vCPU 0 jumps to 0x40000000 in guest B's first C
                   call (guest_b_stage(1), right after its MMU is on),
                   while CPU 3 may still be in set-up (Q2)
  off-both-nomark  off-both without the stopping CPU's self-mark (Q5)
Writes OUT/runs.jsonl and one line per run.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

DEVICE = "virtio-rng-pci,disable-legacy=on,iommu_platform=on"
G = "tests/demos/guest_b_timer.c"
STAGE5 = "\tguest_b_stage(5U);\n}"
OFF = ('{ register uint64_t x0 __asm__("x0") = 0x84000008UL; '
       '__asm__ volatile("hvc #0" : "+r"(x0) : : "memory"); }')
SEEDS = {
    "off1": f"\tif (vcpu() == 1U) /* probe */\n\t\t{OFF}\n",
    "abort0": "\tif (vcpu() == 0U) /* probe */\n\t\t((void (*)(void))0x40000000UL)();\n",
    "off-both": ("\t{ /* probe */\n\t\tuint64_t f, t;\n"
                 '\t\t__asm__ volatile("mrs %0, cntfrq_el0" : "=r"(f));\n'
                 '\t\tdo __asm__ volatile("isb\\n\\tmrs %0, cntvct_el0" : "=r"(t));\n'
                 "\t\twhile (t < f * 6U);\n"
                 f"\t\t{OFF}\n\t}}\n"),
}
SEEDS["off1-main"] = SEEDS["off1"]
SEEDS["off-both-nomark"] = SEEDS["off-both"]
SEEDS["abort0-early"] = ""
FIRST = "void guest_b_stage(uint32_t stage)\n{\n\tvolatile struct guest_b_status *st = &guest_b_status[vcpu()];\n"
EDITS = {  # (path, text, replacement) applied besides the seed
    "abort0-early": [(G, FIRST, FIRST + "\n\tif (vcpu() == 0U && stage == 1U) /* probe */\n"
                      "\t\t((void (*)(void))0x40000000UL)();\n")],
    "off-both-nomark": [("src/core/partition.c", "\thv_arch_mark_stopped(cpu);\n\tfor (hv_u32 c",
                         "\t/* probe: no self-mark */\n\tfor (hv_u32 c")],
}
WAIT = 12  # s: read at the time limit, after every stop line (stage 5 is about 4.5 s in)


def build(repo, ref, seed, edits, out):
    src = tempfile.mkdtemp(prefix="stop-src-")
    subprocess.run(f"git -C {repo} archive {ref} | tar -x -C {src}", shell=True, check=True)
    p = os.path.join(src, G)
    s = open(p).read()
    assert s.count(STAGE5) == 1, "guest B's stage 5 not found once"
    open(p, "w").write(s.replace(STAGE5, "\tguest_b_stage(5U);\n" + seed + "}"))
    for path, a, b in edits:
        q = os.path.join(src, path)
        t = open(q).read()
        assert t.count(a) == 1, f"{path}: not once: {a!r}"
        open(q, "w").write(t.replace(a, b))
    b = os.path.join(out, "build")
    subprocess.run(["cmake", "--preset", "arm64-qemu", "-B", b, "-DHAVEN_BOOT_PROFILE=qemu-psci",
                    "-DHAVEN_PART_B_VCPUS=2"], cwd=src, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["cmake", "--build", b], cwd=src, check=True, stdout=subprocess.DEVNULL)
    return src, b


def main():
    repo, out, variant, n = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    os.makedirs(out, exist_ok=True)
    ref = "HEAD"
    if variant == "off1-main":
        ref = subprocess.run(["git", "-C", repo, "merge-base", "HEAD", "origin/main"],
                             capture_output=True, text=True, check=True).stdout.strip()
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", ref],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"{variant}: building {commit} with the seed", flush=True)
    src, b = build(repo, ref, SEEDS.get(variant, ""), EDITS.get(variant, []), out)
    grant = os.path.join(repo, "docs/methodology/stage2/20261128-partition-b-vcpus/grant-b2.json")
    with open(os.path.join(out, "runs.jsonl"), "w") as f:
        for i in range(n):
            o = os.path.join(out, f"run{i:02d}")
            rc = subprocess.run([sys.executable, os.path.join(src, "tools/readback/readback.py"), b, grant, o,
                                 "--cpu", "cortex-a72", "--wait", str(WAIT), "--marker", "PROBE: never printed",
                                 "--device", DEVICE],
                                stdout=open(o + ".log", "w"), stderr=subprocess.STDOUT).returncode
            j = os.path.join(o, "readback.json")
            rep = json.load(open(j)) if os.path.exists(j) else {}
            img = os.path.join(o, "haven-image.bin")
            if os.path.exists(img):
                os.remove(img)
            u = os.path.join(o, "uart.log")
            uart = open(u, errors="replace").read() if os.path.exists(u) else ""
            lines = [x.strip() for x in uart.splitlines()
                     if re.search(r"partition stopped|partition stopping|did not stop|PSCI SYSTEM_OFF|Denied stage-2|PANIC|FATAL", x)]
            row = {"variant": variant, "commit": commit, "run": i, "rc": rc, "trigger": rep.get("trigger"),
                   "states": rep.get("cpu_states"), "uart": lines,
                   "findings": sorted({(s, c) for s, c, _ in rep.get("findings", [])})}
            f.write(json.dumps(row) + "\n")
            f.flush()
            print(f"{variant} {i:02d} rc={rc} trigger={row['trigger']} states={row['states']} "
                  f"uart={lines} findings={row['findings']}", flush=True)


if __name__ == "__main__":
    main()
