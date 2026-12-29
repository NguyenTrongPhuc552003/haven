#!/usr/bin/env python3
"""The cluster's GPIO on QEMU (README.md, W3 and S5-3 of
docs/architecture/cockpit-demo.md): partition B drives QEMU virt's PL061
(pin 0 toggles every period, pin 1 is the heartbeat); partition A tries
once to turn B's pins into inputs, which HAVEN must deny.

Usage: run_gpio.py HAVEN_REPO OUT [CASES]
  CASES  comma-separated, default all:
         G0  the design: B owns the GPIO; A's store is denied; read-back
             against grant-cluster.json finds nothing
         G1  seeded (S5-3): HAVEN also maps the GPIO page into partition A
             at EL2, past stage-2 admission; A's store lands and B's pins
             stop driving; read-back must report it
Builds as 20261227-shared-page does, plus HAVEN_GUEST_B_GPIO. The host
samples the PL061 over QMP (GPIODIR at 0x0903_0400, GPIODATA through the
all-pins mask at 0x0903_03FC): the stand-in for the board's logic analyzer.

Writes OUT/<case>/uart.log, gpio.json and OUT/results.md; exits 0 when
every case passes, 1 when one fails, 2 when it cannot judge.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rs = load("run_shared", os.path.join(HERE, "..", "20261227-shared-page", "run_shared.py"))
pbc = rs.pbc
rs.BASE_FLAGS = rs.BASE_FLAGS + ["-DHAVEN_GUEST_B_GPIO=ON"]
rs.GRANT = os.path.join(HERE, "grant-cluster.json")

GPIODIR, GPIODATA = 0x09030400, 0x090303FC
POKE, POKED = "PARTITION_A: GPIO write attempted", "PARTITION_A: GPIO poke done"
PART = "src/core/partition.c"
A_MAPPED = '''		(unsigned)(PART_A_SIZE >> 20));
'''
# HAVEN's EL2 code maps B's GPIO into A directly, as a bug would, past
# hv_stage2_map_partition's checks (the try bundle's fault-el2-maps-b pattern).
# Inside the feature's #ifdef, so the other builds are untouched.
EL2_MAPS_GPIO = [(PART, A_MAPPED, A_MAPPED + '''#ifdef HAVEN_GUEST_B_GPIO
	{
		extern hv_status_t hv_arch_stage2_map(hv_u32, hv_u64, hv_u64, hv_u64,
						      hv_u32);
		(void)hv_arch_stage2_map(PARTITION_A_ID, PART_B_GPIO_BASE,
					 PART_B_GPIO_BASE, PART_B_GPIO_SIZE,
					 HV_MEM_DEVICE_RW);
	}
#endif
''')]
# name: (title, source edits, read-back finding classes expected)
CASES = {
    "G0": ("B owns the GPIO, A's store denied", [], []),
    "G1": ("seeded S5-3: HAVEN also maps the GPIO into A at EL2", EL2_MAPS_GPIO,
           ["cross-partition alias", "extra binding"]),
}


AFTER_S = 3.0  # the after-window, from the log read that first shows POKE


def advance(phase, t1, log, now):
    """The sampling phase after a log read: "after" from the first read that
    shows POKE, which A prints before its store (POKED comes after it, so
    switching there let samples of a landed store count as "before",
    CI 2026-12-29, PR #341 G1). The caller reads the pins first and the log
    second, and labels the sample with the phase this returns, so a
    "before" sample was taken before A printed POKE, hence before the
    store. Returns (phase, t1), t1 the time the after-window started."""
    if phase == "before" and POKE in log:
        return "after", now
    return phase, t1


def boot(b, d, limit=60):
    """Boot; sample the PL061 before and after A's poke. Returns (log, samples)."""
    uart = os.path.join(d, "uart.log")
    sock = os.path.join(tempfile.gettempdir(), f"gpio-{os.getpid()}.sock")
    for p in (uart, sock):
        if os.path.exists(p):
            os.remove(p)
    cmd = ["qemu-system-aarch64", "-machine", "virt,virtualization=on,gic-version=3,iommu=smmuv3",
           "-cpu", "cortex-a72", "-smp", "4", "-m", "2G", "-display", "none", "-monitor", "none",
           "-nic", "none", "-serial", f"file:{uart}", "-qmp", f"unix:{sock},server,nowait",
           "-device", f"loader,file={b}/haven.bin,addr=0x80000000,force-raw=on,cpu-num=0",
           "-device", f"loader,file={b}/guest_a.bin,addr=0x80800000,force-raw=on",
           "-device", f"loader,file={b}/guest_b.bin,addr={pbc.PART_B_PA_BASE:#x},force-raw=on"]
    q = subprocess.Popen(cmd)
    samples = {"before": [], "after": []}
    try:
        t0 = time.time()
        while not os.path.exists(sock) and time.time() - t0 < 10 and q.poll() is None:
            time.sleep(0.05)
        m = pbc.QMP(sock)
        phase, t1, started = "before", None, False
        while time.time() - t0 < limit and q.poll() is None:
            x = None
            if started:  # pins first, then the log that labels them (advance)
                x = {"t": round(time.time() - t0, 3), "dir": m.read32(GPIODIR), "data": m.read32(GPIODATA)}
            log = open(uart, errors="replace").read() if os.path.exists(uart) else ""
            started = started or "partition B started" in log
            phase, t1 = advance(phase, t1, log, time.time())
            if x is not None:
                samples[phase].append(x)
            if phase == "after" and time.time() - t1 > AFTER_S:
                break
            time.sleep(0.02)
    finally:
        q.kill()
        q.wait()
        if os.path.exists(sock):
            os.remove(sock)
    return open(uart, errors="replace").read() if os.path.exists(uart) else "", samples


def pins(samples, bit):
    return {(s["data"] >> bit) & 1 for s in samples}


def checks(name, log, s):
    after = log.split(POKE, 1)[1] if POKE in log else ""
    # One denial line for A's store into the GPIO page (H5-10): IPA and FAR
    # 0x9030400 (GPIODIR), on CPU 0
    denied = rs.denial(after, "0x9030000", "0x9030400", 0)
    # From the first sample in which B's pins are outputs (B sets GPIODIR
    # when its cluster loop starts) to A's store; a fixed window could start
    # before that on a slow host (CI, 2026-12-29).
    first = next((i for i, x in enumerate(s["before"]) if x["dir"] == 3), None)
    b_before = s["before"][first:] if first is not None else []
    common = [
        ("HAVEN gave B the GPIO", "HAVEN: partition B owns the GPIO at PA=0x9030000" in log),
        ("B drove its pins before A's store (GPIODIR 0x3 from its first setting on)",
         bool(b_before) and all(x["dir"] == 3 for x in b_before)),
        ("pin 0 toggled before A's store", pins(b_before, 0) == {0, 1}),
        ("A tried its store", POKED in log),
    ]
    if name == "G0":
        return common + [
            ("HAVEN denied A's store at the GPIO", denied),
            ("B's pins still outputs after A's store", bool(s["after"]) and all(x["dir"] == 3 for x in s["after"])),
            ("pin 0 still toggled after A's store", pins(s["after"], 0) == {0, 1}),
            ("pin 1 (heartbeat) toggled over the run", pins(s["before"] + s["after"], 1) == {0, 1}),
        ]
    return common + [
        ("A's store was not denied", not denied),
        ("B's pins became inputs (GPIODIR 0 after A's store)", bool(s["after"]) and s["after"][-1]["dir"] == 0),
    ]


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    names = sys.argv[3].split(",") if len(sys.argv) > 3 else list(CASES)
    for tool in ("qemu-system-aarch64", "cmake"):
        if not shutil.which(tool):
            print(f"run_gpio: {tool} not found")
            return 2
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="gpio-")
    lines, worst = ["# Cluster GPIO runs (generated by run_gpio.py)", ""], 0
    for name in names:
        title, edits, want_rb = CASES[name]
        d = os.path.join(out, name)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        b = os.path.join(work, name)
        try:
            rs.build(repo, b, os.path.join(d, "build.log"), [], edits)
            log, samples = boot(b, d)
            p = subprocess.run([sys.executable, os.path.join(repo, "tools", "readback", "readback.py"), b,
                                rs.GRANT, os.path.join(d, "readback"), "--wait", "40", "--marker", POKED],
                               capture_output=True, text=True, timeout=300)
            open(os.path.join(d, "readback.txt"), "w").write(p.stdout + p.stderr)
            try:
                report = json.load(open(os.path.join(d, "readback", "readback.json")))
            except (OSError, ValueError):
                report = None
            # exit status, probe_failure and trigger too (H5-6)
            got_rb, why = rs.readback_verdict(p.returncode, report)
            if got_rb is None:
                raise ValueError(f"read-back cannot be judged: {why}")
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            lines += [f"## {name}: {title}", "", f"cannot judge: {e}", ""]
            worst = max(worst, 2)
            continue
        json.dump(samples, open(os.path.join(d, "gpio.json"), "w"), indent=1)
        cs = checks(name, log, samples) + [(f"read-back findings {got_rb} (expected {want_rb})", got_rb == want_rb)]
        lines += [f"## {name}: {title}", ""] + [f"- {'ok  ' if ok else 'FAIL'} {label}" for label, ok in cs]
        lines += [f"- host samples: {len(samples['before'])} before A's store, {len(samples['after'])} after", ""]
        if not all(ok for _, ok in cs):
            worst = max(worst, 1)
    lines += ["The host samples the pins over QMP every 20 ms or so: enough to see the heartbeat and that pin 0 "
              "moves, not to time it (the board's logic analyzer does that).", ""]
    text = "\n".join(lines)
    open(os.path.join(out, "results.md"), "w").write(text)
    print(text)
    shutil.rmtree(work, ignore_errors=True)
    print("run_gpio:", {0: "PASS", 1: "FAIL", 2: "CANNOT JUDGE"}[worst])
    return worst


if __name__ == "__main__":
    sys.exit(main())
