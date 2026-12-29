"""Tests for demand_check.py (KDAL demand against a HAVEN grant)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import demand_check

HERE = os.path.dirname(os.path.abspath(__file__))

GRANT = {
    "partitions": {"1": [
        {"name": "RAM", "ipa": "0x40000000", "pa": "0x80000000", "size": "0x1000000", "attrs": "RWX"},
        {"name": "GPIO", "ipa": "0x09030000", "pa": "0x09030000", "size": "0x1000", "attrs": "DEVICE_RW"},
        {"name": "RTC", "ipa": "0x09010000", "pa": "0x09010000", "size": "0x1000", "attrs": "DEVICE_R"},
    ]},
    "smmu": {"enabled": True, "streams": {"8": {"partition": 1}}, "allowed_unenforced": []},
    "gic": {"cpus": {"0": 1, "1": 0}, "spis": {"39": {"partition": 1, "cpu": 0}},
            "ppis": {"0": [27]}},
}


def demand(*regions):
    return {"format": "kdal-demand/1", "device-regions": list(regions)}


class DemandCheck(unittest.TestCase):
    def test_met(self):
        d = demand({"description": "gpio", "base-address": "0x9030000", "pages-count": 1,
                    "attributes": "0x3", "interrupts": [{"id": 39}, {"id": 27}], "stream-ids": [8]})
        f, info = demand_check.check(GRANT, d, 1)
        self.assertEqual(f, [])
        self.assertEqual(info, ["not demanded: RTC 0x9010000+0x1000"])

    def test_demand_on_another_partitions_device(self):  # S5-5: KDAL in A demands B's GPIO
        g = {"partitions": {"1": GRANT["partitions"]["1"][:1], "2": [
            {"name": "B GPIO", "ipa": "0x09030000", "pa": "0x09030000", "size": "0x1000", "attrs": "DEVICE_RW"}]},
            "gic": GRANT["gic"]}
        d = demand({"description": "gpio", "base-address": "0x9030000", "pages-count": 1, "attributes": "0x3"})
        f, _ = demand_check.check(g, d, 1)
        self.assertEqual(f, [("gpio", "unmet MMIO demand",
                              "0x9030000-0x9031000 not granted to partition 1; granted to partition 2")])

    def test_unmet(self):
        d = demand({"description": "x", "base-address": "0x9040000", "pages-count": 1, "attributes": "0x3",
                    "interrupts": [{"id": 40}, {"id": 30}], "stream-ids": [9]},
                   {"description": "rtc", "base-address": "0x9010000", "pages-count": 1, "attributes": "0x3"})
        classes = sorted(c for _, c, _ in demand_check.check(GRANT, d, 1)[0])
        self.assertEqual(classes, ["insufficient access", "unmet DMA demand", "unmet MMIO demand",
                                   "unmet interrupt demand", "unmet interrupt demand"])

    def test_other_partition_gets_nothing(self):
        d = demand({"description": "gpio", "base-address": "0x9030000", "pages-count": 1,
                    "attributes": "0x1", "interrupts": [{"id": 39}]})
        self.assertEqual(len(demand_check.check(GRANT, d, 2)[0]), 2)

    def test_region_must_fit_inside(self):
        d = demand({"description": "wide", "base-address": "0x9030000", "pages-count": 2, "attributes": "0x1"})
        self.assertEqual([c for _, c, _ in demand_check.check(GRANT, d, 1)[0]], ["unmet MMIO demand"])


PROVIDED = {"format": "haven-provided/1",
            "emulated-mmio": [{"name": "GICD", "ipa": "0x08000000", "size": "0x10000"},
                              {"name": "GICR", "ipa": "0x080a0000", "size": "0x40000"}],
            "other-owner-interrupts": {"26": "EL2 physical timer", "29": "secure physical timer"}}


class Provided(unittest.TestCase):
    """20261219-kdal-demand-v2: what HAVEN gives outside the grant."""

    def gic_and_timer(self):
        return demand({"description": "interrupt-controller@8000000", "base-address": "0x8000000",
                       "pages-count": 16, "attributes": "0x3"},
                      {"description": "interrupt-controller@8000000", "region": 1,
                       "base-address": "0x80a0000", "pages-count": 64, "attributes": "0x3"},
                      {"description": "timer", "pages-count": 0, "attributes": "0x3",
                       "interrupts": [{"id": 29}, {"id": 30}, {"id": 27}, {"id": 26}]})

    def test_without_provided_everything_is_unmet(self):
        f, _ = demand_check.check(GRANT, self.gic_and_timer(), 1)
        self.assertEqual(len(f), 5)  # two GIC regions, INTIDs 29, 30, 26

    def test_emulated_and_other_owner_are_information(self):
        f, info = demand_check.check(GRANT, self.gic_and_timer(), 1, PROVIDED)
        self.assertEqual(f, [("timer", "unmet interrupt demand", "INTID 30 not granted to partition 1")])
        self.assertEqual(sum(i.startswith("emulated by HAVEN: interrupt-controller") for i in info), 2)
        self.assertEqual(sum(i.startswith("not a partition's: timer") for i in info), 2)

    def test_emulated_range_must_contain_the_demand(self):
        d = demand({"description": "gicr", "base-address": "0x80a0000", "pages-count": 96, "attributes": "0x3"})
        f, _ = demand_check.check(GRANT, d, 1, PROVIDED)
        self.assertEqual([c for _, c, _ in f], ["unmet MMIO demand"])


class SmmuId(unittest.TestCase):
    """XC-17: a StreamID is granted behind one SMMU."""

    def test_same_stream_other_smmu_is_unmet(self):
        d = demand({"description": "dma", "pages-count": 0, "attributes": "0x3", "smmu-id": 1, "stream-ids": [8]})
        f, _ = demand_check.check(GRANT, d, 1)
        self.assertEqual(f, [("dma", "unmet DMA demand", "StreamID 8 behind SMMU 1 not granted to partition 1")])

    def test_smmu_zero_when_absent(self):
        d = demand({"description": "dma", "pages-count": 0, "attributes": "0x3", "stream-ids": [8]})
        self.assertEqual(demand_check.check(GRANT, d, 1)[0], [])

    def test_grant_names_the_smmu(self):
        g = json.loads(json.dumps(GRANT))
        g["smmu"]["streams"]["8"]["smmu"] = 1
        d = demand({"description": "dma", "pages-count": 0, "attributes": "0x3", "smmu-id": 1, "stream-ids": [8]})
        self.assertEqual(demand_check.check(g, d, 1)[0], [])


class Main(unittest.TestCase):
    def run_main(self, provided):
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for name, obj in (("g.json", GRANT), ("d.json", demand()), ("p.json", provided)):
                paths.append(os.path.join(d, name))
                with open(paths[-1], "w") as f:
                    json.dump(obj, f)
            r = subprocess.run([sys.executable, os.path.join(HERE, "demand_check.py"), paths[0], paths[1],
                                "--partition", "1", "--provided", paths[2]], capture_output=True, text=True)
            return r.returncode, r.stdout

    def test_good_provided_file(self):
        self.assertEqual(self.run_main(PROVIDED)[0], 0)

    def test_bad_provided_format(self):
        rc, out = self.run_main({"format": "other"})
        self.assertEqual(rc, 2, out)


if __name__ == "__main__":
    unittest.main()
