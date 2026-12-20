#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The board kit's host tools and variant grants (20261217-board-kit K3, K5)."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_serial_sha  # noqa: E402
import variant_grant  # noqa: E402
import verify_kit  # noqa: E402

GOOD = """probe: HAVEN-PROBE 1
probe: CurrentEL 0x2
probe: HCR_EL2 0x80000000
probe: MPIDR_EL1 0x81000400
probe: mem 0x80000000 pages 0x50000 attr 0xf Reserved
probe: mem 0xD0000000 pages 0x30000 attr 0xf Conventional
probe: mem 0x100000000 pages 0x300000 attr 0xf Conventional
"""


class VerifyKit(unittest.TestCase):
    def answers(self, text):
        return [ok for _, ok, _ in verify_kit.verdicts(text)]

    def test_all_pass(self):
        self.assertEqual(self.answers(GOOD), [True] * 6)

    def test_e2h_set(self):
        self.assertFalse(self.answers(GOOD.replace("HCR_EL2 0x80000000", "HCR_EL2 0x480000000"))[1])

    def test_el1(self):
        self.assertFalse(self.answers(GOOD.replace("CurrentEL 0x2", "CurrentEL 0x1"))[0])

    def test_other_boot_cpu(self):
        self.assertFalse(self.answers(GOOD.replace("0x81000400", "0x81000000"))[2])

    def test_haven_range_taken(self):
        text = GOOD.replace("probe: mem 0xD0000000 pages 0x30000 attr 0xf Conventional",
                            "probe: mem 0xD0000000 pages 0x20000 attr 0xf Conventional\n"
                            "probe: mem 0xF0000000 pages 0x10000 attr 0xf BootServicesData")
        self.assertEqual(self.answers(text)[3:5], [False, True])

    def test_missing_lines_are_unknown(self):
        self.assertEqual(self.answers("nothing here"), [None] * 6)


class Variants(unittest.TestCase):
    def setUp(self):
        with open(variant_grant.BASE) as f:
            self.base = json.load(f)

    def a_cpus(self, g):
        return sorted(int(c) for c, p in g["gic"]["cpus"].items() if int(p) == 1)

    def test_vcpu_counts(self):
        for v, n in (("n2", 2), ("n3", 3), ("n8", 8), ("b2", 8), ("first-light", 2)):
            self.assertEqual(self.a_cpus(variant_grant.derive(self.base, v)), list(range(n)), v)

    def test_b2_gives_cpu_9_to_b(self):
        g = variant_grant.derive(self.base, "b2")
        self.assertEqual(int(g["gic"]["cpus"]["9"]), 2)
        self.assertEqual(g["gic"]["ppis"]["9"], [27])

    def test_first_light_has_no_uart(self):
        g = variant_grant.derive(self.base, "first-light")
        self.assertFalse(any("UART" in r["name"] for r in g["partitions"]["1"]))
        self.assertEqual(g["gic"]["spis"], {"330": {"partition": 0, "cpu": 0}})
        self.assertNotIn(330, g["gic"]["guest_enabled"]["0"])

    def test_maintenance_ppi_kept(self):
        for v in variant_grant.VARIANTS:
            self.assertEqual(variant_grant.derive(self.base, v)["gic"]["maintenance_ppi"], 25)


class SerialSha(unittest.TestCase):
    KIT = {"tag": "t", "files": [{"path": "variants/n3/haven.bin", "sha256": "a" * 64},
                                 {"path": "Image", "sha256": "b" * 64}]}

    def test_match_and_mismatch(self):
        log = ("haven-boot: load haven.bin at 0xf0000000 size 0x10 sha256 " + "a" * 64 + "\n"
               "haven-boot: load Image at 0x100000000 size 0x20 sha256 " + "c" * 64 + "\n")
        rows, bad = check_serial_sha.check(log, self.KIT)
        self.assertEqual(bad, 1)
        self.assertIn("variants/n3/haven.bin", rows[0])

    def test_banner_commit(self):  # 20261219-build-identity, B3
        kit = dict(self.KIT, haven_commit="52bc20c1d578" + "0" * 28)
        ok = check_serial_sha.check_commit("Haven hypervisor starting\n  Commit:  52bc20c1d578\n", kit)
        other = check_serial_sha.check_commit("  Commit:  0123456789ab\n", kit)
        none = check_serial_sha.check_commit("haven-boot: load ...\n", kit)
        self.assertEqual(ok[1], 0)
        self.assertTrue(ok[0].startswith("ok"))
        self.assertEqual(other[1], 1)
        self.assertTrue(other[0].startswith("MISMATCH"))
        self.assertEqual(none, ("unknown  HAVEN banner: no Commit line in the log", 0))
        self.assertEqual(check_serial_sha.check_commit("  Commit:  unknown\n", kit)[1], 1)
        # 20261220-r2-build-ci, B2: a modified tree's build never matches
        dirty = check_serial_sha.check_commit("  Commit:  52bc20c1d578-dirty\n", kit)
        self.assertEqual(dirty[1], 1)
        self.assertTrue(dirty[0].startswith("MISMATCH"))


if __name__ == "__main__":
    unittest.main()
