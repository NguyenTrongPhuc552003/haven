#!/usr/bin/env python3
"""M5 (KDAL's demand against the grant) on CI's Linux boots.

Usage: linux-demand-check.py OUT

OUT is run_n.py's output (OUT/N2/uart.log, OUT/N3/uart.log). For each boot
the demand KDAL printed is checked as the campaign checks it
(tools/campaign/linux2.py: m5, the grants of scenarios linux2 and linux3,
what HAVEN emulates); the demand and the verdict are printed. Exits 0 when
both verdicts are "pass" (the recorded baseline, KNOWN_DEMAND), 1 when
not (docs/methodology/stage2/20261219-kdal-demand-v2, rows V1 to V4).
"""
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "campaign"))
import linux2  # noqa: E402

GRANTS = {2: linux2.GRANT,
          3: os.path.join(REPO, "docs", "methodology", "stage2", "20261128-readback-n3", "grant-n3.json")}


def main():
    out = sys.argv[1]
    ok = True
    for n, grant in GRANTS.items():
        d = os.path.join(out, f"N{n}")
        with open(os.path.join(d, "uart.log"), errors="replace") as f:
            text = f.read()
        v, ev, demand = linux2.m5(text, grant, n, d)
        print(f"== N{n}: M5 {v}")
        for e in ev:
            print(f"   {e}")
        if demand is not None:
            print(json.dumps(json.loads(demand), indent=1))
        ok = ok and v == "pass"
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
