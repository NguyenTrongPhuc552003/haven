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


if __name__ == "__main__":
    unittest.main()
