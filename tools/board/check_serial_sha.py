#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""After a boot: did haven-boot.efi load the kit's files? The loader prints
"haven-boot: load FILE at ADDR size N sha256 HEX" for every file before
ExitBootServices; this compares each with KIT.json and names the variant
the root's haven.bin and partition-a.dtb came from (20261217-board-kit K5).

Usage: check-serial-sha.py SERIAL_LOG KIT.json
Exit 0 when every loaded file is in the kit with that SHA-256.
"""
import json
import re
import sys

LOAD = re.compile(r"haven-boot: load (\S+) at 0x[0-9a-fA-F]+ size 0x([0-9a-fA-F]+) sha256 ([0-9a-fA-F]{64})")


def check(text, kit):
    by_sha = {}
    for f in kit["files"]:
        by_sha.setdefault(f["sha256"].lower(), []).append(f["path"])
    rows, bad = [], 0
    for m in LOAD.finditer(text):
        name, size, sha = m.group(1), int(m.group(2), 16), m.group(3).lower()
        paths = [p for p in by_sha.get(sha, []) if p.rsplit("/", 1)[-1] == name]
        if paths:
            rows.append(f"ok       {name} ({size} bytes) = {', '.join(paths)}")
        else:
            rows.append(f"MISMATCH {name} ({size} bytes) sha256 {sha} is not the kit's {name}")
            bad += 1
    return rows, bad


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
        return 2
    text = open(argv[1], errors="replace").read()
    kit = json.load(open(argv[2]))
    rows, bad = check(text, kit)
    for r in rows:
        print(r)
    if not rows:
        print("check-serial-sha: no 'haven-boot: load' lines in the log")
        return 1
    print(f"check-serial-sha: {len(rows)} files, {bad} mismatched (kit {kit.get('tag')})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
