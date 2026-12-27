"""compare_aliases (W2c, docs/architecture/cockpit-demo.md): an alias is
allowed only inside a range both partitions grant as shared, and H must
give that range exactly the grant's single writer.

Run: python3 -m unittest discover -s tools/readback -p 'test_*.py'
"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("readback", os.path.join(HERE, "readback.py"))
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)

PA, SZ = 0xA4800000, 0x200000
RO, RW = 0b01, 0b11  # S2AP


def grant(a_attrs="R", b_attrs="RW", a_shared=True, b_shared=True):
    def reg(attrs, shared, ipa):
        r = {"name": "shared", "ipa": hex(ipa), "pa": hex(PA), "size": hex(SZ), "attrs": attrs}
        if shared:
            r["shared"] = True
        return r
    return {"1": [{"name": "A RAM", "ipa": "0x40000000", "pa": "0x80800000", "size": "0x20000000",
                   "attrs": "RWX"}, reg(a_attrs, a_shared, 0x71000000)],
            "2": [{"name": "B RAM", "ipa": "0x60000000", "pa": "0xa0800000", "size": "0x4000000",
                   "attrs": "RWX"}, reg(b_attrs, b_shared, 0x64000000)]}


def h(a_ap=RO, b_ap=RW, a_size=SZ):
    return {"1": [{"pa": 0x80800000, "size": 0x20000000, "s2ap": RW}, {"pa": PA, "size": a_size, "s2ap": a_ap}],
            "2": [{"pa": 0xA0800000, "size": 0x4000000, "s2ap": RW}, {"pa": PA, "size": SZ, "s2ap": b_ap}]}


def classes(f):
    return sorted(c for _, c, _ in f)


class SharedAlias(unittest.TestCase):
    def test_granted_single_writer_is_clean(self):
        self.assertEqual(rb.compare_aliases(h(), grant()), [])

    def test_undeclared_alias_is_a_finding(self):
        self.assertEqual(classes(rb.compare_aliases(h(), grant(a_shared=False))), ["cross-partition alias"])

    def test_two_writers_in_h(self):  # S5-1: A's mapping became writable
        self.assertEqual(classes(rb.compare_aliases(h(a_ap=RW), grant())), ["shared writer drift"])

    def test_wrong_writer_in_h(self):  # A writes, B reads: single writer, but not the granted one
        self.assertEqual(classes(rb.compare_aliases(h(a_ap=RW, b_ap=RO), grant())), ["shared writer drift"])

    def test_no_writer_in_h(self):
        self.assertEqual(classes(rb.compare_aliases(h(b_ap=RO), grant())), ["shared writer drift"])

    def test_grant_with_two_writers(self):  # the grant itself breaks the rule
        self.assertIn("shared writer drift", classes(rb.compare_aliases(h(a_ap=RW), grant(a_attrs="RW"))))

    def test_shared_mapping_past_the_range(self):  # S5-2: A maps more than the shared range
        f = rb.compare_aliases(h(a_size=2 * SZ), grant())
        self.assertIn("cross-partition alias", classes(f))

    def test_two_readers(self):
        self.assertEqual(rb.compare_aliases(h(b_ap=RO), grant(b_attrs="R")), [])


if __name__ == "__main__":
    unittest.main()
