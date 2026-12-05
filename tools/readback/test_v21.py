#!/usr/bin/env python3
"""Read-back v21 (docs/methodology/stage2/20261203-readback-v21, row W1):
rule P, a granted PPI left enabled on a CPU where HAVEN runs no
partition."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import readback  # noqa: E402

# B1's two-vCPU grant (grant-b2.json): A on CPU 0, B on CPUs 2 and 3.
GRANT = {"cpus": {"0": 1, "1": 0, "2": 2, "3": 2},
         "ppis": {"2": [27], "3": [27]},
         "haven_ppis": {"0": [26], "2": [26], "3": [26]}}


def gic(*enabled):
    """Four CPUs; enabled[i] is the set of INTIDs enabled on CPU i."""
    return {"cpus": [{"isenabler0": sum(1 << b for b in on)} for on in enabled]}


class Parked(unittest.TestCase):
    def run_p(self, g, served, waiting=()):
        f, rep = readback.compare_parked(g, GRANT, served, waiting)
        return [(s, c) for s, c, _ in f], rep

    def test_running_cpus(self):
        g = gic({26}, set(), {26, 27}, {26, 27})
        self.assertEqual(self.run_p(g, [1, 0, 2, 2])[0], [])

    def test_parked_with_granted_ppi(self):
        g = gic({26}, set(), {26, 27}, {27})
        self.assertEqual(self.run_p(g, [1, 0, 2, 0])[0],
                         [("CPU 3 PPI 27", "stale interrupt binding")])

    def test_parked_with_nothing_enabled(self):
        g = gic({26}, set(), {26, 27}, set())
        self.assertEqual(self.run_p(g, [1, 0, 2, 0])[0], [])

    def test_parked_with_haven_ppi(self):
        g = gic({26}, set(), {26, 27}, {26})
        self.assertEqual(self.run_p(g, [1, 0, 2, 0])[0],
                         [("CPU 3 PPI 26", "stale interrupt binding")])

    def test_waiting_cpu(self):
        g = gic({26}, set(), {26, 27}, {27})
        self.assertEqual(self.run_p(g, [1, 0, 2, 0], waiting={3})[0], [])

    def test_cpu_granted_to_no_partition(self):
        g = gic({26}, {27}, {26, 27}, {26, 27})
        self.assertEqual(self.run_p(g, [1, 0, 2, 2])[0], [])

    def test_no_table(self):
        self.assertEqual(self.run_p(gic(set(), set(), set(), set()), None), ([], None))

    def test_report(self):
        g = gic({26}, set(), {26, 27}, {27})
        self.assertEqual(self.run_p(g, [1, 0, 2, 0])[1],
                         [{"cpu": 3, "granted": 2, "enabled": [27]}])



# v21a (the independent review of 2026-12-04, point 7).
GRANT_M = dict(GRANT, maintenance_ppi=25)


def full_gic(enabled):
    """A GIC snapshot compare_gic accepts; enabled[i] as in gic()."""
    return {"ctlr": (1 << 4) | (1 << 1), "nirq": 64, "isenabler": [0, 0],
            "igroupr": [0xFFFFFFFF, 0xFFFFFFFF], "irouter": [0] * 32,
            "cpus": [{"typer": c << 32, "isenabler0": sum(1 << b for b in on)}
                     for c, on in enumerate(enabled)]}


class ParkedV21a(unittest.TestCase):
    def run_p(self, g, served, waiting=(), grant=GRANT_M):
        f, rep = readback.compare_parked(g, grant, served, waiting)
        return [(s, c) for s, c, _ in f], rep

    def test_parked_cpu0(self):
        g = gic({26, 25}, set(), {26, 27, 25}, {26, 27, 25})
        self.assertEqual(self.run_p(g, [0, 0, 2, 2])[0],
                         [("CPU 0 PPI 25", "stale interrupt binding"),
                          ("CPU 0 PPI 26", "stale interrupt binding")])

    def test_maintenance_ppi_left_enabled(self):
        g = gic({26, 25}, set(), {26, 27, 25}, {25})
        self.assertEqual(self.run_p(g, [1, 0, 2, 0])[0],
                         [("CPU 3 PPI 25", "stale interrupt binding")])

    def test_maintenance_ppi_not_judged_without_a_grant_entry(self):
        g = gic({26, 25}, set(), {26, 27, 25}, {25})
        self.assertEqual(self.run_p(g, [1, 0, 2, 0], grant=GRANT)[0], [])

    def test_cpu_running_the_wrong_partition_is_drift_not_p(self):
        g = gic({26}, set(), {26, 27}, {26, 27})
        served = [1, 0, 2, 1]
        self.assertEqual(self.run_p(g, served)[0], [])
        cf, _ = readback.compare_cpus(served, GRANT_M)
        self.assertEqual([(s, c) for s, c, _ in cf], [("CPU 3", "CPU assignment drift")])

    def test_served_shorter_than_the_gic(self):
        g = gic({26}, set(), {26, 27}, {27})
        self.assertEqual(self.run_p(g, [1, 0, 2])[0], [])

    def test_waiting_as_compare_cpus_decides(self):
        grant = dict(GRANT_M, cpus_on_request=[3])
        served = [1, 0, 2, 0]
        vcpus = {"partition": 2, "count": 1, "state": [readback.VCPU_OFF]}
        _, crep = readback.compare_cpus(served, grant, vcpus)
        idle = {x["cpu"] for x in crep if x.get("waiting")}
        self.assertEqual(idle, {3})
        g = gic({26}, set(), {26, 27}, {27})
        self.assertEqual(self.run_p(g, served, idle, grant)[0], [])

    def test_with_compare_gic_a_parked_cpu_has_no_missing_binding(self):
        # Everything off on parked CPU 3: compare_gic alone calls PPIs 26
        # and 27 missing; with P's CPUs dropped, nothing is left there.
        g = full_gic([{26, 25}, set(), {26, 27, 25}, set()])
        served = [1, 0, 2, 0]
        gf, _ = readback.compare_gic(g, GRANT_M)
        self.assertIn(("CPU 3 PPI 27", "missing interrupt binding"), [(s, c) for s, c, _ in gf])
        pf, prep = readback.compare_parked(g, GRANT_M, served)
        f = readback.drop_missing_on(gf, {x["cpu"] for x in prep}) + pf
        self.assertEqual([x for x in f if x[0].startswith("CPU 3")], [])

    def test_with_compare_gic_other_cpus_keep_their_findings(self):
        g = full_gic([{26, 25}, set(), {25}, {27, 25}])
        served = [1, 0, 2, 0]
        gf, _ = readback.compare_gic(g, GRANT_M)
        pf, prep = readback.compare_parked(g, GRANT_M, served)
        f = [(s, c) for s, c, _ in readback.drop_missing_on(gf, {x["cpu"] for x in prep}) + pf]
        self.assertIn(("CPU 2 PPI 27", "missing interrupt binding"), f)
        self.assertIn(("CPU 3 PPI 27", "stale interrupt binding"), f)
        self.assertNotIn(("CPU 3 PPI 26", "missing interrupt binding"), f)


if __name__ == "__main__":
    unittest.main()
