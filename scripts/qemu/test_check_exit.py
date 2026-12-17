"""A QEMU failure is not a finding (HT-05; docs/methodology/stage2/
20261217-qemu-failure-scoring, rows Q1 to Q5).

qemu-direct-check.sh and partition-b-check.py run against stand-ins for
qemu-system-aarch64 placed first on PATH: one that exits 1 at once (QEMU
fails), one that exits 0 at once (the guest powered off), one that runs
and writes nothing (the guest hangs). Linux and macOS only (shell
stand-ins).
"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
STANDINS = {
    "fails": "#!/bin/sh\necho 'qemu-system-aarch64: stand-in failure' >&2\nexit 1\n",
    "powers-off": "#!/bin/sh\nexit 0\n",
    "hangs": "#!/bin/sh\nexec sleep 30\n",
}


def build_dir(root, status_symbol=True):
    """Empty images, and the symbol lists partition-b-check.py reads first."""
    b = os.path.join(root, "build")
    os.makedirs(b)
    for f in ("haven.bin", "guest_a.bin", "guest_b.bin", "guest_b.elf", "haven.elf"):
        open(os.path.join(b, f), "wb").close()
    with open(os.path.join(b, "guest_b.nm"), "w") as f:
        f.write("0000000060001000 B guest_b_status\n" if status_symbol else "0000000060001000 B other\n")
    open(os.path.join(b, "haven.nm"), "w").close()
    return b


def run(tool, standin, status_symbol=True):
    with tempfile.TemporaryDirectory() as root:
        bindir = os.path.join(root, "bin")
        os.makedirs(bindir)
        q = os.path.join(bindir, "qemu-system-aarch64")
        with open(q, "w") as f:
            f.write(STANDINS[standin])
        os.chmod(q, os.stat(q).st_mode | stat.S_IEXEC)
        b = build_dir(root, status_symbol)
        env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
        if tool == "direct":
            cmd = [os.path.join(HERE, "qemu-direct-check.sh"), b, "cortex-a72", "2"]
        else:
            cmd = [sys.executable, os.path.join(HERE, "partition-b-check.py"), b, "cortex-a72", "2"]
        r = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr


@unittest.skipIf(os.name == "nt", "shell stand-ins")
class DirectCheck(unittest.TestCase):
    def test_q1_qemu_fails(self):
        rc, out = run("direct", "fails")
        self.assertEqual(rc, 2, out)
        self.assertIn("QEMU exited with status 1", out)

    def test_q2_guest_hangs(self):
        rc, out = run("direct", "hangs")
        self.assertEqual(rc, 1, out)

    def test_q3_guest_powers_off(self):
        rc, out = run("direct", "powers-off")
        self.assertEqual(rc, 1, out)


@unittest.skipIf(os.name == "nt", "shell stand-ins")
class PartitionBCheck(unittest.TestCase):
    def test_q4_qemu_fails(self):
        rc, out = run("b", "fails")
        self.assertEqual(rc, 2, out)
        self.assertNotIn("Traceback", out)

    def test_q5_no_status_symbol(self):
        rc, out = run("b", "hangs", status_symbol=False)
        self.assertEqual(rc, 2, out)
        self.assertIn("guest_b_status not found", out)


if __name__ == "__main__":
    unittest.main()
