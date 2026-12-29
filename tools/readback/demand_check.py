#!/usr/bin/env python3
"""Check a driver's resource demand against a HAVEN grant.

Usage: demand_check.py GRANT DEMAND --partition N [--provided FILE]

GRANT is a HAVEN grant (format 1, or format 2 in the FF-A vocabulary, see
grant.py). DEMAND is what KDAL reports in /sys/kernel/debug/kdal/demand
(format "kdal-demand/1" or "/2": FF-A device-regions with base-address,
pages-count, attributes, interrupts, smmu-id, stream-ids), with addresses
as the partition sees them (IPA).

FILE (format "haven-provided/1") says what HAVEN gives the partition
outside the grant: "emulated-mmio" (ranges HAVEN traps and emulates, as
the GIC) and "other-owner-interrupts" (INTIDs never a partition's, as the
EL2 and secure physical timers). Demands they cover are information
(docs/methodology/stage2/20261219-kdal-demand-v2).

Findings:
- unmet MMIO demand: a demanded page range is not inside a device region
  granted to the partition (named when another partition holds it: HAVEN
  maps devices identity, so the demanded IPA is compared as a PA);
- insufficient access: granted, but without the demanded read or write;
- unmet interrupt demand: an SPI not granted to the partition, or a PPI
  not granted on any of the partition's CPUs;
- unmet DMA demand: a StreamID not granted to the partition behind that
  SMMU (smmu-id; 0 when absent, the only SMMU a format 1 grant names).
Granted device regions nothing demands are listed as "not demanded"
(information: candidates for a smaller grant), not as findings.

Exit status: 0 every demand is met, 1 findings, 2 bad input.
"""
import argparse
import json
import sys

import grant as grant_file

PAGE = 0x1000
DEV_ACCESS = {"DEVICE_R": 0x1, "DEVICE_RW": 0x3}


def provided_ranges(provided):
    """(ipa, size, name) of each emulated range in a haven-provided/1 dict."""
    return [(int(r["ipa"], 16), int(r["size"], 16), r["name"]) for r in provided.get("emulated-mmio", [])]


def check(g, demand, pid, provided=None):
    """Return (findings, info); g is a format 1 grant, provided a
    haven-provided/1 dict or None."""
    pid = int(pid)
    provided = provided or {}
    emulated = provided_ranges(provided)
    other_owner = {int(i): why for i, why in provided.get("other-owner-interrupts", {}).items()}
    regions = [r for r in g["partitions"].get(str(pid), []) if r["attrs"] in DEV_ACCESS]
    granted = [(int(r["ipa"], 16), int(r["size"], 16), DEV_ACCESS[r["attrs"]], r["name"]) for r in regions]
    gic = g.get("gic", {})
    spis = {int(i) for i, s in gic.get("spis", {}).items() if int(s["partition"]) == pid}
    cpus = {int(c) for c, o in gic.get("cpus", {}).items() if int(o) == pid}
    ppis = {i for c, v in gic.get("ppis", {}).items() if int(c) in cpus for i in v}
    streams = {(int(v.get("smmu", 0)), int(s)) for s, v in g.get("smmu", {}).get("streams", {}).items()
               if int(v["partition"]) == pid}

    findings, used, notes = [], set(), []
    for d in demand.get("device-regions", []):
        name = d.get("description", "?")
        pages = int(d.get("pages-count", 0))
        if pages:
            base = int(d["base-address"], 16)
            end = base + pages * PAGE
            want = int(str(d.get("attributes", "0x3")), 16) & 0x3
            inside = [x for x in granted if x[0] <= base and end <= x[0] + x[1]]
            emul = [x for x in emulated if x[0] <= base and end <= x[0] + x[1]]
            if not inside and emul:
                notes.append(f"emulated by HAVEN: {name} {base:#x}-{end:#x} ({emul[0][2]})")
            elif not inside:
                other = next((o for o, regions in sorted(g["partitions"].items()) if int(o) != pid
                              for r in regions if base < int(r["pa"], 16) + int(r["size"], 16)
                              and int(r["pa"], 16) < end), None)
                findings.append((name, "unmet MMIO demand", f"{base:#x}-{end:#x} not granted to partition {pid}"
                                 + (f"; granted to partition {other}" if other else "")))
            else:
                used.update(x[3] for x in inside)
                if not any(want & x[2] == want for x in inside):
                    findings.append((name, "insufficient access",
                                     f"wants {want:#x}, granted {max(x[2] for x in inside):#x}"))
        for irq in d.get("interrupts", []):
            i = int(irq["id"])
            ok = i in spis if i >= 32 else i in ppis if i >= 16 else False
            if not ok and i in other_owner:
                notes.append(f"not a partition's: {name} INTID {i} ({other_owner[i]})")
            elif not ok:
                findings.append((name, "unmet interrupt demand", f"INTID {i} not granted to partition {pid}"))
        smmu = int(d.get("smmu-id", 0))
        for sid in d.get("stream-ids", []):
            if (smmu, int(sid)) not in streams:
                where = f" behind SMMU {smmu}" if smmu else ""
                findings.append((name, "unmet DMA demand", f"StreamID {sid}{where} not granted to partition {pid}"))
    info = notes + [f"not demanded: {x[3]} {x[0]:#x}+{x[1]:#x}" for x in granted if x[3] not in used]
    return findings, info


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("grant")
    ap.add_argument("demand")
    ap.add_argument("--partition", required=True, type=int)
    ap.add_argument("--provided", help="haven-provided/1 file: what HAVEN emulates or keeps")
    a = ap.parse_args()
    try:
        g = grant_file.load(a.grant)
        demand = json.load(open(a.demand))
        provided = json.load(open(a.provided)) if a.provided else None
        if provided is not None:
            if provided.get("format") != "haven-provided/1":
                raise ValueError("provided format is not haven-provided/1")
            provided_ranges(provided)
            {int(i) for i in provided.get("other-owner-interrupts", {})}
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"bad input: {e}")
        return 2
    if not str(demand.get("format", "")).startswith("kdal-demand/"):
        print("bad input: demand format is not kdal-demand/*")
        return 2
    findings, info = check(g, demand, a.partition, provided)
    for name, cls, detail in findings:
        print(f"  FINDING {name}: {cls} ({detail})")
    for line in info:
        print(f"  info {line}")
    print("RESULT every demand is met by the grant" if not findings else f"RESULT {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
