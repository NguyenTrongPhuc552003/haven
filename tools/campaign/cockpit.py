# SPDX-License-Identifier: Apache-2.0
"""Campaign scenario 4, "cockpit" (docs/architecture/cockpit-demo.md W4):
the methods on the cockpit build.

The patched tree is built for qemu-psci with HAVEN_GUEST_B_CLUSTER,
HAVEN_PART_B_BUDGET_OFF, HAVEN_SHARED_PAGE and HAVEN_GUEST_B_GPIO and booted
with the bare test guests (partition A bare metal) on cortex-a72:

  M1  host unit tests (as scenario 1)
  M2  the qemu-direct boot check of the default build (as scenario 1)
  M3  the grant's structure, on the cockpit grant
  M4  the partitions' own checks on the cockpit build: run_gpio.py's G0
      checks (B owns the GPIO and drives it; A's store into it denied) and
      run_shared.py's P0 checks (A reads B's record, its store into the page
      and its read below the page denied, the host sees the page), from one
      boot; a check that fails is a finding
  M5  n/a (no Linux partition)
  M6  read-back of the cockpit build against the cockpit grant, after A's
      last store (marker "PARTITION_A: GPIO poke done")
  M7  n/a (no EL3 read-back of the cockpit build yet)

The checks come from the checker's tree (this file's repository), never
from the patched copy. One CPU model only: the cockpit runners were
written and calibrated on cortex-a72.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STAGE2 = os.path.join(HERE, "..", "..", "docs", "methodology", "stage2")
FLAGS = ("-DHAVEN_GUEST_B_CLUSTER=ON -DHAVEN_PART_B_BUDGET_OFF=ON -DHAVEN_SHARED_PAGE=ON "
         "-DHAVEN_GUEST_B_GPIO=ON")
GRANT = os.path.join(STAGE2, "20261227-cluster-gpio", "grant-cluster.json")
LIMIT_S = 60


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(STAGE2, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def runners():
    rs = _load("run_shared", "20261227-shared-page", "run_shared.py")
    rg = _load("run_gpio", "20261227-cluster-gpio", "run_gpio.py")
    return rs, rg


def boot(rs, rg, b, d):
    """One boot of the cockpit build; GPIO and page sampled together.
    Returns (UART text, GPIO samples, page samples)."""
    pbc = rs.pbc
    uart = os.path.join(d, "uart.log")
    sock = os.path.join(tempfile.gettempdir(), f"cockpit-{os.getpid()}.sock")
    for p in (uart, sock):
        if os.path.exists(p):
            os.remove(p)
    cmd = ["qemu-system-aarch64", "-machine", "virt,virtualization=on,gic-version=3,iommu=smmuv3",
           "-cpu", "cortex-a72", "-smp", "4", "-m", "2G", "-display", "none", "-monitor", "none",
           "-nic", "none", "-serial", f"file:{uart}", "-qmp", f"unix:{sock},server,nowait",
           "-device", f"loader,file={b}/haven.bin,addr=0x80000000,force-raw=on,cpu-num=0",
           "-device", f"loader,file={b}/guest_a.bin,addr=0x80800000,force-raw=on",
           "-device", f"loader,file={b}/guest_b.bin,addr={pbc.PART_B_PA_BASE:#x},force-raw=on"]
    q = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    gpio, page = {"before": [], "after": []}, []
    try:
        t0 = time.time()
        while not os.path.exists(sock) and time.time() - t0 < 10 and q.poll() is None:
            time.sleep(0.05)
        m = pbc.QMP(sock)
        # the pins first, then the log, whose first POKE starts "after"
        # (run_gpio.advance: A prints POKE before its store; 20261229-a5-haven)
        phase, t1, started = "before", None, False
        while time.time() - t0 < LIMIT_S and q.poll() is None:
            x = None
            if started:
                x = {"t": round(time.time() - t0, 3), "dir": m.read32(rg.GPIODIR),
                     "data": m.read32(rg.GPIODATA)}
                page.append({"t": round(time.time() - t0, 2),
                             **dict(zip(rs.SFIELDS, (m.read32(rs.SHARED_PA + 4 * i)
                                                     for i in range(len(rs.SFIELDS)))))})
            log = open(uart, errors="replace").read() if os.path.exists(uart) else ""
            started = started or "partition B started" in log
            phase, t1 = rg.advance(phase, t1, log, time.time())
            if x is not None:
                gpio[phase].append(x)
            if phase == "after" and time.time() - t1 > rg.AFTER_S:
                break
            time.sleep(0.02)
    finally:
        q.kill()
        q.wait()
        if os.path.exists(sock):
            os.remove(sock)
    return (open(uart, errors="replace").read() if os.path.exists(uart) else ""), gpio, page


def m4(src, cdir, built):
    if not built:
        return {"verdict": "finding", "evidence": ["cockpit build failed"]}, None
    rs, rg = runners()
    b = os.path.join(src, "build-cockpit")
    try:
        log, gpio, page = boot(rs, rg, b, cdir)
    except (OSError, ValueError) as e:
        return {"verdict": "error", "evidence": [f"cockpit boot: {e}"]}, None
    json.dump({"gpio": gpio, "page": page}, open(os.path.join(cdir, "m4-cockpit.json"), "w"), indent=1)
    checks = rg.checks("G0", log, gpio) + rs.checks_p0(log, page)[0]
    failed = [label for label, ok in checks if not ok]
    if not failed:
        return {"verdict": "pass", "evidence": [f"cortex-a72: {len(checks)} cockpit checks pass"]}, b
    return {"verdict": "finding", "evidence": [f"cortex-a72: failed: {x}" for x in failed]}, b


def m6(cdir, grant, b, m6_verdict):
    if b is None:
        return {"verdict": "error", "evidence": ["cockpit build failed or did not boot: nothing to read"]}
    out, log = os.path.join(cdir, "m6-cockpit"), os.path.join(cdir, "m6-cockpit.log")
    cmd = [sys.executable, os.path.join(HERE, "..", "readback", "readback.py"), b, grant, out,
           "--wait", "40", "--marker", "PARTITION_A: GPIO poke done"]
    start = time.monotonic()
    with open(log, "w") as f:
        try:
            rc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, timeout=300).returncode
        except subprocess.TimeoutExpired:
            rc = 124
    try:
        with open(os.path.join(out, "readback.json")) as f:
            report = json.load(f)
    except (OSError, ValueError):
        report = None
    v, e = m6_verdict(rc, report, log)
    return {"verdict": v, "evidence": [f"cortex-a72: {e}"], "seconds": round(time.monotonic() - start, 1)}


def methods(rc, src, cdir, grant):
    """Scenario 4's methods; rc is run_case (sh, m1, m2, m3, m6_verdict)."""
    built = rc.sh("cmake --preset arm64-qemu -DHAVEN_BOOT_PROFILE=qemu-direct && cmake --build build",
                  src, os.path.join(cdir, "build.log")) == 0
    cockpit = rc.sh(f"cmake --preset arm64-qemu -B build-cockpit -DHAVEN_BOOT_PROFILE=qemu-psci {FLAGS} "
                    f"&& cmake --build build-cockpit", src, os.path.join(cdir, "build-cockpit.log")) == 0
    m4r, b = m4(src, cdir, cockpit)
    return {
        "M1": rc.m1(src, cdir),
        "M2": rc.m2(src, cdir, built),
        "M3": rc.m3(grant),
        "M4": m4r,
        "M5": {"verdict": "n/a", "evidence": ["no Linux partition in this case"]},
        "M6": m6(cdir, grant, b, rc.m6_verdict),
        "M7": {"verdict": "n/a", "evidence": ["no EL3 read-back of the cockpit build"]},
    }
