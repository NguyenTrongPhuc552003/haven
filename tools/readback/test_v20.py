#!/usr/bin/env python3
"""Read-back v20 (docs/methodology/stage2/20261201-readback-v20, row V1):
HCR_EL2's trap bits (rule T) and each stage-2 STE's VMID against HAVEN's
record (S1), the CPUs' VMIDs and the other tables (S2)."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import readback  # noqa: E402

GRANT = {"cpus": {"0": 1, "1": 0, "2": 2, "3": 0}}
HAVEN_HCR = 0x80080039  # HCR_HAVEN_DEFAULT: VM, FMO, IMO, AMO, TSC, RW
STE_S2 = 1 | (6 << 1)  # VALID, CONFIG = stage 2


def regs(hcr=HAVEN_HCR, vmid=0):
    return {"VTTBR_EL2": vmid << 48, "HCR_EL2": hcr}


def table(*entries, n=16):
    """A stream table of n STEs; entries are (sid, word0, vmid, ttb)."""
    t = bytearray(64 * n)
    for sid, w0, vmid, ttb in entries:
        struct.pack_into("<4Q", t, 64 * sid, w0, 0, vmid, ttb)
    return bytes(t)


class Traps(unittest.TestCase):
    def run_t(self, cpu_regs, waiting=()):
        f, rep, note = readback.compare_cpu_traps(cpu_regs, GRANT, waiting)
        return [(s, d) for s, _, d in f], note

    def test_haven_value(self):
        self.assertEqual(self.run_t({0: regs(), 1: regs(0), 2: regs(), 3: regs(0)}), ([], None))

    def test_each_bit(self):
        for name, bit in (("IMO", 4), ("FMO", 3), ("AMO", 5), ("TSC", 19)):
            f, _ = self.run_t({0: regs(), 2: regs(HAVEN_HCR & ~(1 << bit))})
            self.assertEqual(f, [("CPU 2", f"HCR_EL2.{name} clear, granted to partition 2")], name)

    def test_tsc_dropped_everywhere(self):  # blind H10
        f, note = self.run_t({0: regs(HAVEN_HCR & ~(1 << 19)), 2: regs(HAVEN_HCR & ~(1 << 19))})
        self.assertEqual([s for s, _ in f], ["CPU 0", "CPU 2"])
        self.assertIsNone(note)

    def test_not_granted_or_waiting(self):
        f, _ = self.run_t({1: regs(0), 3: regs(0), 2: regs(0)}, waiting={2})
        self.assertEqual(f, [])

    def test_values_differ_is_an_observation(self):
        f, note = self.run_t({0: regs(), 2: regs(HAVEN_HCR | (1 << 13))})  # TWI on CPU 2 only
        self.assertEqual(f, [])
        self.assertIn("differ", note)

    def test_el3_cpu_regs(self):
        snap = {"el3_sysregs": {"VTTBR_EL2": 1 << 48, "HCR_EL2": HAVEN_HCR, "TTBR0_EL2": 5}, "el3_cpu": 0}
        self.assertEqual(readback.el3_cpu_regs(snap), {0: {"VTTBR_EL2": 1 << 48, "HCR_EL2": HAVEN_HCR}})
        self.assertEqual(readback.el3_cpu_regs({"el3_sysregs": {"HCR_EL2": 1}, "el3_cpu": None}), {})


class DmaVmids(unittest.TestCase):
    CPU = {0: 1, 2: 2}

    def run_s(self, t, haven, vmids=None):
        f, _ = readback.compare_dma_vmids(t, haven, self.CPU if vmids is None else vmids)
        return [(s, c, d) for s, c, d in f]

    def haven(self, **by_sid):
        v = [0] * readback.SMMU_MAX_STREAMS
        for sid, vmid in by_sid.items():
            v[int(sid[1:])] = vmid
        return v

    def test_as_haven_builds_it(self):
        self.assertEqual(self.run_s(table((8, STE_S2, 0xC0, 0xA4000000)), self.haven(s8=0xC0)), [])

    def test_w21(self):
        f = self.run_s(table((8, STE_S2, 0xC1, 0xA4000000)), self.haven(s8=0xC0))
        self.assertEqual(f, [("SID 8", "DMA VMID drift", "S2VMID 0xc1, HAVEN invalidates 0xc0")])

    def test_haven_records_none(self):
        f = self.run_s(table((8, STE_S2, 0xC0, 0xA4000000)), self.haven())
        self.assertEqual(f, [("SID 8", "DMA VMID drift", "S2VMID 0xc0, HAVEN records none")])

    def test_h4_cpu_vmid(self):
        f = self.run_s(table((8, STE_S2, 0x1, 0xA4000000)), self.haven(s8=0x1))
        self.assertEqual(f, [("SID 8", "DMA VMID shared", "S2VMID 0x1 is CPU 0's VMID")])

    def test_two_tables_one_vmid(self):
        t = table((8, STE_S2, 0xC0, 0xA4000000), (9, STE_S2, 0xC0, 0xA4100000))
        f = self.run_s(t, self.haven(s8=0xC0, s9=0xC0))
        self.assertEqual(f, [("SIDs 8, 9", "DMA VMID shared", "S2VMID 0xc0 with 2 stage-2 tables")])

    def test_one_table_one_vmid(self):
        t = table((8, STE_S2, 0xC0, 0xA4000000), (9, STE_S2, 0xC0, 0xA4000000))
        self.assertEqual(self.run_s(t, self.haven(s8=0xC0, s9=0xC0)), [])

    def test_abort_bypass_invalid_ignored(self):
        t = table((8, 1, 0x1, 0), (9, 1 | (4 << 1), 0x1, 0), (10, STE_S2 & ~1, 0x1, 0))
        self.assertEqual(self.run_s(t, self.haven()), [])

    def test_no_symbol_skips_s1_only(self):
        t = table((8, STE_S2, 0x1, 0xA4000000))
        self.assertEqual(self.run_s(t, None), [("SID 8", "DMA VMID shared", "S2VMID 0x1 is CPU 0's VMID")])
        self.assertEqual(self.run_s(table((8, STE_S2, 0xC1, 0xA4000000)), None), [])

    def test_cpu_vmids(self):
        r = {0: regs(vmid=1), 1: regs(0), 2: regs(vmid=2), 3: regs(0)}
        self.assertEqual(readback.cpu_vmids(r, GRANT), {0: 1, 2: 2})
        self.assertEqual(readback.cpu_vmids(r, GRANT, waiting={2}), {0: 1})


class ReadSteVmids(unittest.TestCase):
    def setUp(self):
        self.saved = readback.symbol

    def tearDown(self):
        readback.symbol = self.saved

    def test_through_the_pointer(self):
        base = readback.IMG_PA
        mem = bytearray(0x3000)
        struct.pack_into("<Q", mem, 0x100, base + 0x2000)  # hv_smmu_ste_vmid -> the array
        struct.pack_into("<H", mem, 0x2000 + 2 * 8, 0xC0)  # stream 8
        readback.symbol = lambda nm, elf, name: base + 0x100
        v, why = readback.read_ste_vmids(bytes(mem), None, "haven.elf")
        self.assertEqual((len(v), v[8], v[7], why), (readback.SMMU_MAX_STREAMS, 0xC0, 0, None))

    def test_pointer_outside_the_image(self):
        base = readback.IMG_PA
        for target in (base - 0x1000, base + 0x2F00, 0):  # below, past the end, null
            mem = bytearray(0x3000)
            struct.pack_into("<Q", mem, 0x100, target)
            readback.symbol = lambda nm, elf, name: base + 0x100
            v, why = readback.read_ste_vmids(bytes(mem), None, "haven.elf")
            self.assertIsNone(v)
            self.assertIn("outside", why)

    def test_no_symbol(self):
        def missing(nm, elf, name):
            raise SystemExit("not found")
        readback.symbol = missing
        v, why = readback.read_ste_vmids(b"", None, "haven.elf")
        self.assertIsNone(v)
        self.assertIn("not in this image", why)


if __name__ == "__main__":
    unittest.main()
