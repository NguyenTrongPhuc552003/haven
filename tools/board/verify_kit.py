#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Before any boot: does the firmware leave HAVEN what the board kit needs?
Reads haven-probe.efi's output (logs/probe.txt from probe.nsh, or a serial
log) and answers four questions (20261217-board-kit K5):

  1. CurrentEL is 2 (EL2)
  2. HCR_EL2.E2H is 0 (HAVEN runs nVHE)
  3. the boot CPU is MPIDR 0x400 (core 4, HAVEN's logical CPU 0)
  4. HAVEN's three ranges are free (Conventional memory in the EFI map):
     HAVEN 0xF000_0000 + 8 MiB, partition A 0x1_0000_0000 + 2 GiB,
     partition B 0xE000_0000 + 64 MiB

Each answer is PASS, FAIL or UNKNOWN (the line is not in the log).
Exit 0 only when all four pass. Python 3, standard library only.

Usage: verify-kit.py PROBE_LOG
"""
import re
import sys

RANGES = (("HAVEN", 0xF0000000, 0x800000), ("partition A", 0x100000000, 0x80000000),
          ("partition B", 0xE0000000, 0x4000000))
KV = re.compile(r"probe: (\S+) 0x([0-9a-fA-F]+)\s*$")
MEM = re.compile(r"probe: mem 0x([0-9a-fA-F]+) pages 0x([0-9a-fA-F]+) attr 0x[0-9a-fA-F]+ (\S+)")
E2H = 1 << 34
MPIDR_AFF = 0xFF00FFFFFF


def parse(text):
    kv, mem = {}, []
    for line in text.replace("\r", "").replace("\0", "").split("\n"):
        m = MEM.search(line)
        if m:
            mem.append((int(m.group(1), 16), int(m.group(2), 16) * 4096, m.group(3)))
            continue
        m = KV.search(line)
        if m:
            kv.setdefault(m.group(1), int(m.group(2), 16))
    return kv, mem


def free(mem, base, size):
    """True if [base, base + size) lies in Conventional ranges, False if any
    part is something else, None if the map does not cover it."""
    pos, end = base, base + size
    for start, length, kind in sorted(mem):
        if start <= pos < start + length:
            if kind != "Conventional":
                return False
            pos = start + length
            if pos >= end:
                return True
    return None if pos == base else False


def verdicts(text):
    kv, mem = parse(text)
    out = []
    el = kv.get("CurrentEL")
    out.append(("CurrentEL is 2", None if el is None else el == 2, f"CurrentEL {el}"))
    hcr = kv.get("HCR_EL2")
    out.append(("HCR_EL2.E2H is 0", None if hcr is None else not hcr & E2H,
                "HCR_EL2 n/a" if hcr is None else f"HCR_EL2 {hcr:#x}"))
    mp = kv.get("MPIDR_EL1")
    out.append(("boot CPU is MPIDR 0x400", None if mp is None else (mp & MPIDR_AFF) == 0x400,
                "MPIDR n/a" if mp is None else f"MPIDR_EL1 {mp:#x}"))
    for name, base, size in RANGES:
        ok = free(mem, base, size) if mem else None
        note = ("no memory map in the log" if not mem else
                "" if ok else "not in the memory map" if ok is None else "taken by the firmware")
        out.append((f"{name} range {base:#x} + {size:#x} free", ok, note))
    return out


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
        return 2
    raw = open(argv[1], "rb").read()
    text = raw.decode("utf-16-le", "replace") if raw[:2] == b"\xff\xfe" else raw.decode("utf-8", "replace")
    results = verdicts(text)
    for what, ok, note in results:
        word = "UNKNOWN" if ok is None else ("PASS" if ok else "FAIL")
        print(f"{word:8} {what}{'  (' + note + ')' if note else ''}")
    good = all(ok for _, ok, _ in results)
    print("verify-kit: " + ("all pass; the boot scripts may be run" if good else "do not boot HAVEN yet"))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
