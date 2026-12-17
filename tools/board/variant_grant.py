#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""One board-kit variant's grant, derived from the canonical board grant
(configs/cix-p1/grant-cixp1-v2.json; 20261217-board-kit K3).

Variants:
  n2, n3, n8   partition A with 2, 3 or 8 vCPUs on logical CPUs 0 to N-1
  b2           n8, and partition B on logical CPUs 8 and 9
  first-light  n2, and partition A without UART2: HAVEN's console is UART2
               (HAVEN_CIX_FIRST_LIGHT), so SPI 330 is HAVEN's, never enabled

Usage: variant_grant.py VARIANT [BASE_GRANT] > grant.json
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(HERE, "..", "..", "configs", "cix-p1", "grant-cixp1-v2.json")
VARIANTS = ("n2", "n3", "n8", "b2", "first-light")
UART2_SPI = "330"


def a_vcpus(variant):
    return {"n2": 2, "n3": 3, "n8": 8, "b2": 8, "first-light": 2}[variant]


def derive(base, variant):
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant {variant}; one of {', '.join(VARIANTS)}")
    g = copy.deepcopy(base)
    gic = g["gic"]
    n = a_vcpus(variant)
    a_cpus = {str(c) for c, p in gic["cpus"].items() if int(p) == 1}
    for c in sorted(a_cpus, key=int):
        if int(c) >= n:
            gic["cpus"][c] = 0
            for key in ("ppis", "haven_ppis", "guest_enabled"):
                gic.get(key, {}).pop(c, None)
    gic["cpus_on_request"] = [c for c in gic.get("cpus_on_request", []) if c < n]
    if variant == "b2":
        gic["cpus"]["9"] = 2
        gic["ppis"]["9"] = list(gic["ppis"]["8"])
        gic["haven_ppis"]["9"] = list(gic["haven_ppis"]["8"])
    if variant == "first-light":
        g["partitions"]["1"] = [r for r in g["partitions"]["1"] if "UART" not in r["name"]]
        gic["spis"] = {UART2_SPI: {"partition": 0, "cpu": 0}}
        gic["guest_enabled"] = {c: [i for i in v if str(i) != UART2_SPI]
                                for c, v in gic.get("guest_enabled", {}).items()}
    g["source"] = f"board kit variant {variant}, derived by tools/board/variant_grant.py from {g['source']}"
    return g


def main(argv):
    if len(argv) not in (2, 3):
        print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
        return 2
    with open(argv[2] if len(argv) == 3 else BASE) as f:
        base = json.load(f)
    json.dump(derive(base, argv[1]), sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
