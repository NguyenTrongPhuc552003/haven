#!/usr/bin/env python3
"""Checks of the cockpit runners against crafted logs (runners.md of this
record: H5-2, H5-6, H5-10). No QEMU: each test feeds a runner's own check
function a synthetic log or read-back report and asserts its verdict.

Run: python3 -m unittest discover -s docs/methodology/stage2/20261229-a5-haven -p "test_*.py" -v
"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
STAGE2 = os.path.join(HERE, "..")


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(STAGE2, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rs = load("run_shared", "20261227-shared-page/run_shared.py")
hmi = load("run_hmi", "20261229-linux-hmi/run_hmi.py")
gpio = load("run_gpio", "20261227-cluster-gpio/run_gpio.py")
crash = load("run_crash", "20261227-crash-containment/run_crash.py")


def record(ticks):
    """What B's publish() writes after `ticks` periods: (ticks, beat, speed, seq)."""
    return ticks, ticks // 500, rs.fold((ticks // 100) % 240), 2 * ticks


def label(checks, start):
    hits = [ok for lab, ok in checks if lab.startswith(start)]
    if len(hits) != 1:
        raise AssertionError(f"no single check starting {start!r} in {[lab for lab, _ in checks]}")
    return hits[0]


def shared_log(reads):
    return "".join(f"PARTITION_A: shared read ticks={t} misses=0 beat={b} speed={s} seq={q}\r\n"
                   for t, b, s, q in reads)


def hmi_log(reads):
    return "".join(f"HMI: speed={s} km/h ticks={t} misses=0 beat={b} seq={q}\r\n" for t, b, s, q in reads)


class WriterInvariants(unittest.TestCase):
    """H5-2: a consistent record passes; a torn one fails, though its sequence
    number is even (the old check passed it)."""

    def test_publish_records_pass(self):
        for t in (1, 99, 100, 499, 500, 986, 12000, 12099, 23999, 24000, 1234567):
            self.assertEqual(rs.record_violations(*record(t)), [], t)

    def test_fold(self):
        self.assertEqual([rs.fold(t) for t in (0, 60, 120, 121, 180, 239)], [0, 60, 120, 119, 60, 1])

    def test_torn_reads_fail(self):
        t, b, s, q = record(1000)
        self.assertEqual(rs.record_violations(t, b - 1, s, q), ["beat"])  # beat from the update before
        self.assertEqual(rs.record_violations(t, b, s + 1, q), ["speed"])
        self.assertEqual(rs.record_violations(t, b, s, q - 2), ["seq"])  # even, stale
        self.assertEqual(rs.record_violations(t + 1, b, s, q), ["seq"])  # ticks of the next update

    def test_shared_check_catches_a_torn_line(self):
        good = [record(986), record(1972)]
        torn = [record(986), (2000, 3, rs.fold(20), 4000)]  # beat of tick 1999, seq even
        lab = "every read A logged keeps the writer's invariants"
        self.assertTrue(label(rs.checks_p0(shared_log(good), [])[0], lab))
        self.assertFalse(label(rs.checks_p0(shared_log(torn), [])[0], lab))

    def test_hmi_check_catches_a_torn_line(self):
        good = [record(t) for t in (2000, 2500, 3000)]
        torn = good[:2] + [(3000, 6, rs.fold(30), 6002)]  # seq of the next update
        lab = "every read keeps the writer's invariants"
        self.assertTrue(label(hmi.checks(hmi_log(good), [])[0], lab))
        self.assertFalse(label(hmi.checks(hmi_log(torn), [])[0], lab))


class Denials(unittest.TestCase):
    """H5-10 (and H5-4's log line): the denial must be one line."""

    LINE = "HAVEN: Denied stage-2 violation IPA=0x9030000 FAR=0x9030400 ESR=0x939f0047 cpu=0 n=4\r\n"

    def gpio_g0(self, after):
        log = "PARTITION_A: GPIO write attempted\r\n" + after
        s = {"before": [], "after": []}
        return label(gpio.checks("G0", log, s), "HAVEN denied A's store at the GPIO")

    def test_one_line_denial(self):
        self.assertTrue(self.gpio_g0(self.LINE))

    def test_split_substrings_are_not_a_denial(self):
        # the old check took the IPA from one line and "cpu=0" from another
        split = ("HAVEN: Denied stage-2 violation IPA=0x9030000 FAR=0x9030400 ESR=0x939f0047 cpu=2 n=4\r\n"
                 "HAVEN: Denied stage-2 violation IPA=0x60000000 FAR=0x60000000 ESR=0x93c08006 cpu=0 n=1\r\n")
        self.assertFalse(self.gpio_g0(split))

    def test_other_address_or_unknown_ipa(self):
        self.assertFalse(self.gpio_g0(self.LINE.replace("FAR=0x9030400", "FAR=0x9030000")))
        self.assertFalse(self.gpio_g0(self.LINE.replace("IPA=0x9030000", "IPA=unknown")))

    def test_shared_denial(self):
        line = "HAVEN: Denied stage-2 violation IPA=0x71000000 FAR=0x71000100 ESR=0x9385004e cpu=0 n=2\n"
        self.assertTrue(rs.denial(line, "0x71000000", "0x71000100", 0))
        self.assertFalse(rs.denial(line, "0x71000000", "0x71000100", 2))
        self.assertFalse(rs.denial("x " + line, "0x71000000", "0x71000100", 0))


class GpioPhase(unittest.TestCase):
    """Coordinator item (CI 2026-12-29, PR #341 G1): the before-window ends at
    POKE, which A prints before its store, not at POKED."""

    def test_poke_starts_after(self):
        log = "partition B started\r\n" + gpio.POKE + "\r\n"
        self.assertEqual(gpio.advance("before", None, log, 5.0), ("after", 5.0))

    def test_store_before_poked_is_not_before(self):
        # A printed POKE and stored; POKED not yet in the log: old switch stayed "before"
        log = "partition B started\r\n" + gpio.POKE + "\r\n"
        self.assertNotIn(gpio.POKED, log)
        self.assertEqual(gpio.advance("before", None, log, 5.0)[0], "after")

    def test_no_poke_stays_before_and_after_keeps_its_start(self):
        self.assertEqual(gpio.advance("before", None, "partition B started\r\n", 1.0), ("before", None))
        log = gpio.POKE + "\r\n" + gpio.POKED + "\r\n"
        self.assertEqual(gpio.advance("after", 5.0, log, 7.0), ("after", 5.0))


class ReadbackVerdict(unittest.TestCase):
    """H5-6: an empty findings list counts only from a clean run at the marker."""

    def test_clean_run(self):
        self.assertEqual(rs.readback_verdict(0, {"trigger": "marker", "findings": []}), ([], ""))

    def test_findings(self):
        rep = {"trigger": "marker", "findings": [["H", "access drift", "x"], ["H", "shared writer drift", "y"]]}
        self.assertEqual(rs.readback_verdict(1, rep)[0], ["access drift", "shared writer drift"])

    def test_probe_failure_is_not_nothing_found(self):
        rep = {"cpu": "cortex-a72", "findings": [], "probe_failure": "QEMU exited"}
        self.assertIsNone(rs.readback_verdict(2, rep)[0])

    def test_time_limit_is_not_the_marker(self):
        rep = {"trigger": "time limit (40 s, partition A did not print 'x')", "findings": []}
        self.assertIsNone(rs.readback_verdict(0, rep)[0])

    def test_exit_and_findings_disagree(self):
        self.assertIsNone(rs.readback_verdict(1, {"trigger": "marker", "findings": []})[0])
        self.assertIsNone(rs.readback_verdict(0, {"trigger": "marker", "findings": [["H", "c", "d"]]})[0])
        self.assertIsNone(rs.readback_verdict(1, None)[0])


class CrashK0(unittest.TestCase):
    """H5-10: K0 needs about 200 periods after the panic, not 1."""

    def samples(self, up):
        rec = {"magic": crash.CLUSTER_MAGIC, "state": 1, "ticks": 0, "misses": 0}
        return {"pre0": (0.0, dict(rec)), "pre1": (3.0, dict(rec, ticks=900)),
                "post0": (4.0, dict(rec, ticks=1000)), "post1": (7.0, dict(rec, ticks=1000 + up))}

    def kept_running(self, up):
        return label(crash.checks(self.samples(up), "", crash.CASES["K0"][2])[0], "B kept running after the panic")

    def test_threshold(self):
        self.assertEqual(crash.CASES["K0"][2], 200)
        self.assertTrue(self.kept_running(890))  # CI's K0, 2026-12-29
        self.assertFalse(self.kept_running(1))  # a stall after one period
        self.assertFalse(self.kept_running(150))


if __name__ == "__main__":
    unittest.main()
