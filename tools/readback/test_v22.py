#!/usr/bin/env python3
"""Read-back v22 (docs/methodology/stage2/20261205-cpu-state, row C1):
HAVEN's per-CPU lifecycle state, rules H (halted), P judged by state and
K (state against the partition table)."""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import readback  # noqa: E402
from test_v21 import GRANT, gic  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OFF, SETUP, RUN, PARKED, GUEST_OFF, STOPPED, HALTED = range(7)


def pairs(f):
    return [(s, c) for s, c, _ in f]


class Header(unittest.TestCase):
    def test_values_match_cpu_state_h(self):
        text = open(os.path.join(ROOT, "include", "haven", "cpu_state.h")).read()
        got = {m[1].lower().replace("_", "-"): int(m[2])
               for m in re.finditer(r"#define HV_CPU_STATE_(\w+) (\d+)U", text)}
        self.assertEqual(got, {v: k for k, v in readback.CPU_STATE.items()})


class ParkedByState(unittest.TestCase):
    def run_p(self, g, states, served=None, waiting=()):
        f, rep = readback.compare_parked(g, GRANT, served, waiting, states)
        return pairs(f)

    def test_judged_states(self):
        g = gic({26}, set(), {26, 27}, {27})
        for st in (OFF, PARKED, HALTED):
            self.assertEqual(self.run_p(g, [RUN, OFF, RUN, st]),
                             [("CPU 3 PPI 27", "stale interrupt binding")], st)

    def test_states_not_judged(self):
        g = gic({26}, set(), {26, 27}, {26, 27})
        for st in (SETUP, RUN, GUEST_OFF, STOPPED):
            self.assertEqual(self.run_p(g, [RUN, OFF, RUN, st]), [], st)

    def test_state_decides_not_the_table(self):
        # CPU 3 halted with its table entry still B: judged by its state
        g = gic({26}, set(), {26, 27}, {26, 27})
        self.assertEqual(self.run_p(g, [RUN, OFF, RUN, HALTED], served=[1, 0, 2, 2]),
                         [("CPU 3 PPI 26", "stale interrupt binding"),
                          ("CPU 3 PPI 27", "stale interrupt binding")])

    def test_never_started_cpu_waiting_for_cpu_on(self):
        g = gic({26}, set(), {26, 27}, {27})
        self.assertEqual(self.run_p(g, [RUN, OFF, RUN, OFF], waiting={3}), [])

    def test_ungranted_cpu_not_judged(self):
        g = gic({26}, {27}, {26, 27}, {26, 27})
        self.assertEqual(self.run_p(g, [RUN, HALTED, RUN, RUN]), [])

    def test_without_states_as_v21(self):
        g = gic({26}, set(), {26, 27}, {27})
        self.assertEqual(self.run_p(g, None, served=[1, 0, 2, 0]),
                         [("CPU 3 PPI 27", "stale interrupt binding")])


class HaltedAndBookkeeping(unittest.TestCase):
    def test_halted_granted_cpu(self):
        f = readback.compare_states([HALTED, OFF, RUN, RUN], [1, 0, 2, 2], GRANT)
        self.assertEqual(pairs(f), [("CPU 0", "CPU halted by HAVEN")])

    def test_halted_cpu_not_granted_is_no_finding(self):
        self.assertEqual(readback.compare_states([RUN, HALTED, RUN, RUN], [1, 0, 2, 2], GRANT), [])

    def test_running_with_no_partition(self):
        f = readback.compare_states([RUN, OFF, RUN, RUN], [1, 0, 2, 0], GRANT)
        self.assertEqual(pairs(f), [("CPU 3", "CPU state drift")])

    def test_partition_on_a_parked_cpu(self):
        for st in (OFF, PARKED, GUEST_OFF):
            f = readback.compare_states([RUN, OFF, RUN, st], [1, 0, 2, 2], GRANT)
            self.assertEqual(pairs(f), [("CPU 3", "CPU state drift")], st)

    def test_consistent_states(self):
        for st, got in ((SETUP, 2), (SETUP, 0), (RUN, 2), (STOPPED, 2), (PARKED, 0), (GUEST_OFF, 0), (OFF, 0)):
            self.assertEqual(readback.compare_states([RUN, OFF, RUN, st], [1, 0, 2, got], GRANT), [], (st, got))

    def test_without_states(self):
        self.assertEqual(readback.compare_states(None, [1, 0, 2, 0], GRANT), [])

    def test_unknown_state_is_named(self):
        self.assertEqual(readback.state_name(9), "unknown (9)")



class V22a(unittest.TestCase):
    """v22a, after the independent review (points 6 and 9)."""

    def test_drift_names_the_state(self):
        f, _ = readback.compare_cpus([1, 0, 2, 0], GRANT, None, [RUN, OFF, RUN, PARKED])
        self.assertEqual([(s, c) for s, c, _ in f], [("CPU 3", "CPU assignment drift")])
        self.assertTrue(f[0][2].endswith("; state parked"), f[0][2])

    def test_drift_without_states_as_before(self):
        f, _ = readback.compare_cpus([1, 0, 2, 0], GRANT)
        self.assertEqual(f[0][2], "granted to partition 2, HAVEN runs no partition")

    def test_constants_come_from_the_table(self):
        for name, value in (("off", readback.STATE_OFF), ("setup", readback.STATE_SETUP),
                            ("running", readback.STATE_RUNNING), ("parked", readback.STATE_PARKED),
                            ("guest-off", readback.STATE_GUEST_OFF), ("stopped", readback.STATE_STOPPED),
                            ("halted", readback.STATE_HALTED)):
            self.assertEqual(readback.CPU_STATE[value], name)

    def test_image_without_the_word(self):
        orig = readback.symbol

        def missing(nm, elf, name):
            raise SystemExit(f"{name} not in {elf}")
        readback.symbol = missing
        try:
            self.assertIsNone(readback.read_cpu_states(b"", None, "haven.elf"))
        finally:
            readback.symbol = orig
        self.assertEqual(readback.compare_states(None, [1, 0, 2, 2], GRANT), [])

    def test_halted_cpu_not_granted_is_an_observation(self):
        self.assertEqual(readback.halted_not_granted([RUN, HALTED, RUN, RUN], GRANT), [1])
        self.assertEqual(readback.halted_not_granted([HALTED, OFF, RUN, RUN], GRANT), [])
        self.assertEqual(readback.halted_not_granted(None, GRANT), [])


if __name__ == "__main__":
    unittest.main()
