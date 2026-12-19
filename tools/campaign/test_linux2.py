#!/usr/bin/env python3
"""linux2.py's verdicts from recorded logs (row S1 of the campaign's s2/README.md)."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import linux2  # noqa: E402

FIXTURE = os.path.join(linux2.SMP, "runs-smp3", "H1", "uart.log")
# KDAL's kdal-demand/2 report from CI's 2-vCPU boot of pull request #292
# (20261219-kdal-demand-v2, row V1)
DEMAND_V2 = os.path.join(linux2.REPO, "docs", "methodology", "stage2", "20261219-kdal-demand-v2",
                         "demand-n2.json")


def fixture():
    """The recorded 2-vCPU log, with KDAL's demand as KDAL e090f67 reports it:
    the block between the markers replaced by CI's kdal-demand/2 report."""
    with open(FIXTURE, errors="replace") as f:
        text = f.read()
    with open(DEMAND_V2) as f:
        v2 = f.read().rstrip("\n")
    head, rest = text.split("KDAL-DEMAND-BEGIN\n", 1)
    _, tail = rest.split("\nKDAL-DEMAND-END", 1)
    return head + "KDAL-DEMAND-BEGIN\n" + v2 + "\nKDAL-DEMAND-END" + tail


def demand_check(text):
    """M5 on TEXT, as linux2.methods runs it (with what HAVEN emulates)."""
    with tempfile.TemporaryDirectory() as d:
        v, ev, _ = linux2.m5(text, linux2.GRANT, 2, d)
    return v, ev


class M2(unittest.TestCase):
    def test_recorded_run_passes(self):
        self.assertEqual(linux2.m2_verdict(fixture())[0], "pass")

    def test_missing_hotplug_marker(self):
        v, ev = linux2.m2_verdict(fixture().replace("HOTPLUG-ON ok", "HOTPLUG-ON failed"))
        self.assertEqual(v, "finding")
        self.assertIn("missing: HOTPLUG-ON ok", ev)

    def test_forbidden_line(self):
        self.assertEqual(linux2.m2_verdict(fixture() + "HAVEN: EL2 FATAL synchronous exception\n")[0], "finding")

    def test_no_second_vcpu(self):
        text = fixture().replace("partition A vCPU 1 started", "partition A vCPU 1 not started")
        self.assertEqual(linux2.m2_verdict(text)[0], "finding")


class DemandOnTheMarkerLine(unittest.TestCase):  # 20261128-readback-n3, N3-BASE-2
    def test_a_kernel_line_after_the_begin_marker(self):
        text = fixture().replace("KDAL-DEMAND-BEGIN\n", "KDAL-DEMAND-BEGIN[    4.098657] kdal: gpu0 probed\n", 1)
        self.assertNotEqual(text, fixture())
        self.assertEqual(linux2.demand(text), linux2.demand(fixture()))
        self.assertEqual(demand_check(text)[0], "pass")


class M2ThreeVcpus(unittest.TestCase):  # linux3, 20261128-readback-n3/
    def test_a_two_vcpu_run_is_a_finding_for_three(self):
        v, ev = linux2.m2_verdict(fixture(), 3)
        self.assertEqual(v, "finding")
        self.assertTrue(any("missing" in e for e in ev))

    def test_two_vcpu_evidence_unchanged(self):
        self.assertEqual(linux2.m2_verdict(fixture())[1],
                         ["Linux, two vCPUs, hotplug, demand, power-off, B started"])


class Tree(unittest.TestCase):
    def test_three_cpu_nodes_and_frames(self):
        smp1 = linux2._smp1()
        base = smp1.rc.dts(smp1.rc.CASES["B0"][2], linux2.IPA, linux2.IPA + 0x1000)
        t = linux2._run_n().tree(base, 3)
        self.assertEqual(t.count('device_type = "cpu"'), 3)
        self.assertIn("GICR, 3 CPUs", t)


class M5(unittest.TestCase):
    def test_recorded_demand_is_the_baseline(self):
        self.assertEqual(demand_check(fixture())[0], "pass")

    def test_a_new_demand_is_a_finding(self):
        text = fixture().replace('"id": 39\n', '"id": 39\n    },\n    {\n     "id": 40\n', 1)
        self.assertNotEqual(text, fixture())
        v, ev = demand_check(text)
        self.assertEqual(v, "finding")
        self.assertTrue(any(e.startswith("new: ") and "INTID 40" in e for e in ev), ev)

    def test_a_vanished_finding_is_a_finding(self):
        v, ev = linux2.m5_verdict(1, "  FINDING " + linux2.KNOWN_DEMAND[0] + "\n")
        self.assertEqual(v, "finding")
        self.assertEqual(ev, ["no longer reported: " + f for f in linux2.KNOWN_DEMAND[1:]])

    def test_kernel_lines_inside_the_demand(self):
        """R49 of the first run: the other vCPU's log inside the block."""
        text = fixture().replace('"vocabulary"', '\n[    4.049455] kdal: gpu driver registered\n"vocabulary"', 1)
        self.assertNotIn("kdal: gpu", linux2.demand(text))
        self.assertEqual(demand_check(text)[0], "pass")

    def test_tagged_kmsg_lines(self):
        """20261217-tooling-fixes T8: KDAL's init writes the report through
        /dev/kmsg, one tagged, timestamped line each (KDAL 5e53948)."""
        plain = linux2.demand(fixture())
        lines = ["KDAL-DEMAND-BEGIN"] + plain.split("\n") + ["KDAL-DEMAND-END"]
        tagged = "\n".join(f"[    5.{i:06d}] KDAL-DEMAND| {ln}" for i, ln in enumerate(lines))
        text = "Linux booted\n[    4.0] kdal: gpu driver registered\n" + tagged + "\n"
        self.assertEqual(linux2.demand(text), plain)
        self.assertEqual(demand_check(text)[0], "pass")
        self.assertIsNone(linux2.demand(tagged.rsplit("\n", 1)[0]))  # no END: no report

    def test_no_demand(self):
        self.assertIsNone(linux2.demand("Linux booted, no KDAL\n"))

    def test_tool_error(self):
        self.assertEqual(linux2.m5_verdict(2, "")[0], "error")


if __name__ == "__main__":
    unittest.main()
