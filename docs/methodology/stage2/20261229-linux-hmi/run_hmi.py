#!/usr/bin/env python3
"""The cockpit's HMI on QEMU (README.md, W6 of
docs/architecture/cockpit-demo.md): Linux in partition A shows the speed
the cluster in partition B publishes in the shared page, cannot write the
page, then crashes while B goes on publishing.

Usage: run_hmi.py HAVEN_REPO IMAGE OUT
  IMAGE  the SDK kernel Image (as for run_crash.py)
Builds HAVEN from the repository's HEAD for qemu-psci with partition A on
two vCPUs, HAVEN_GUEST_B_CLUSTER, HAVEN_PART_B_BUDGET_OFF and
HAVEN_SHARED_PAGE (run_crash.py's prepare_case); partition A's /init is
hmi-init.c. Writes OUT/uart.log, OUT/host.json and OUT/results.md; exits 0
when every check passes, 1 when one fails, 2 when it cannot judge.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "run_crash", os.path.join(HERE, "..", "20261227-crash-containment", "run_crash.py"))
crash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crash)
spec = importlib.util.spec_from_file_location(
    "run_shared", os.path.join(HERE, "..", "20261227-shared-page", "run_shared.py"))
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)

FLAGS = ["-DHAVEN_PART_B_BUDGET_OFF=ON", "-DHAVEN_SHARED_PAGE=ON"]
SHARED_PA = 0xA4800000  # SHARED_PAGE_PA, src/platform/qemu-virt/memory.h
SHARED_MAGIC = 0x48564E53
HMI = re.compile(r"HMI: speed=(\d+) km/h ticks=(\d+) misses=(\d+) beat=(\d+) seq=(\d+)")
PANIC = "Kernel panic - not syncing"
LIMIT_S = 180


def initramfs(work):
    init, cpio = os.path.join(work, "init"), os.path.join(work, "initramfs.cpio")
    subprocess.run(["clang", "--target=aarch64-linux-gnu", "-ffreestanding", "-nostdlib", "-static", "-O2",
                    "-fno-stack-protector", "-fuse-ld=lld", "-Wl,-e,_start", "-o", init,
                    os.path.join(HERE, "hmi-init.c")], check=True)
    with open(cpio, "wb") as out:
        crash.entry(out, 1, "dev", 0o040755)
        crash.entry(out, 2, "dev/console", 0o020600, rdev=(5, 1))
        crash.entry(out, 3, "dev/mem", 0o020600, rdev=(1, 1))
        crash.entry(out, 4, "proc", 0o040755)
        crash.entry(out, 5, "init", 0o100755, open(init, "rb").read())
        crash.entry(out, 0, "TRAILER!!!", 0)
    return cpio


def page(m):
    return dict(zip(("magic", "seq", "ticks", "misses", "beat", "speed"),
                    (m.read32(SHARED_PA + 4 * i) for i in range(6))))


def observe(argv, d, qmp_cls):
    uart = os.path.join(d, "uart.log")
    sock = os.path.join(tempfile.gettempdir(), f"hmi-{os.getpid()}.sock")
    for p in (uart, sock):
        if os.path.exists(p):
            os.remove(p)
    cmd = [a.replace("@UART@", uart).replace("@QMP@", sock) for a in argv]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    host = []
    try:
        deadline = time.time() + LIMIT_S
        for _ in range(50):
            if os.path.exists(sock):
                break
            time.sleep(0.1)
        m = qmp_cls(sock)
        if not crash.wait_for(uart, PANIC, proc, deadline):
            raise RuntimeError("Linux did not crash within the limit")
        for _ in range(2):  # after the panic, 3 s apart
            time.sleep(0.5 if not host else 3.0)
            host.append({"t": round(time.time(), 2), **page(m)})
    finally:
        proc.kill()
        proc.wait()
        if os.path.exists(sock):
            os.remove(sock)
    return open(uart, errors="replace").read(), host


def checks(log, host):
    reads = [tuple(map(int, g)) for g in HMI.findall(log)]
    after = log.split("HMI: write attempted", 1)[1] if "HMI: write attempted" in log else ""
    return [
        ("HAVEN mapped the shared page", "HAVEN: shared page PA=0xa4800000" in log),
        ("the HMI read the cluster's record at least 8 times", len(reads) >= 8),
        ("B's ticks rose across the HMI's reads", len(reads) >= 2 and reads[-1][1] > reads[0][1]),
        ("the gauge moved (speed values differ)", len({r[0] for r in reads}) >= 2),
        # speed, ticks, misses, beat, seq: the writer's invariants (H5-2)
        ("every read keeps the writer's invariants (beat, speed, seq from ticks)",
         bool(reads) and not any(shared.record_violations(r[1], r[3], r[0], r[4]) for r in reads)),
        # FAR is Linux's virtual address of its /dev/mem mapping, so only the
        # IPA is fixed; the line must be one denial line (H5-4)
        ("HAVEN denied the HMI's store into the page",
         bool(re.search(r"^HAVEN: Denied stage-2 violation IPA=0x71000000 FAR=0x[0-9a-f]+ ESR=0x[0-9a-f]+ "
                        r"cpu=\d+ n=\d+\r?$", after, re.M))),
        ("the HMI saw its store had no effect", "HMI: write had no effect" in log),
        ("Linux crashed on request", ("sysrq: Trigger a crash" in log or "HMI: crashing partition A" in log)
         and PANIC in log),
        ("B went on publishing after the panic (host view, ticks +1000 in 3 s)",
         len(host) == 2 and all(h["magic"] == SHARED_MAGIC for h in host)
         and host[1]["ticks"] - host[0]["ticks"] >= 1000),
        ("no HAVEN fault", "EL2 FATAL" not in log and "HAVEN PANIC" not in log.upper()),
    ], reads


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    repo, image, out = (os.path.abspath(x) for x in sys.argv[1:4])
    for tool in ("qemu-system-aarch64", "clang", "dtc", "cmake"):
        if not shutil.which(tool):
            print(f"run_hmi: {tool} not found")
            return 2
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="hmi-")
    try:
        cpio = initramfs(work)
        logs = os.path.join(work, "logs")
        os.makedirs(logs)
        argv, _, _, _ = crash.prepare_case(repo, image, cpio, work, logs, FLAGS)
        log, host = observe(argv, out, crash.deps()[1].QMP)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
        print(f"run_hmi: cannot judge: {e}")
        return 2
    finally:
        shutil.rmtree(work, ignore_errors=True)
    json.dump(host, open(os.path.join(out, "host.json"), "w"), indent=1)
    cs, reads = checks(log, host)
    lines = ["# HMI run (generated by run_hmi.py)", ""] + [f"- {'ok  ' if ok else 'FAIL'} {label}" for label, ok in cs]
    lines += [""] + [f"- HMI read: speed {r[0]} km/h, ticks {r[1]}, misses {r[2]}, beat {r[3]}, seq {r[4]}"
                     for r in reads]
    if len(host) == 2:
        lines.append(f"- host after the panic: ticks {host[0]['ticks']} then {host[1]['ticks']}")
    lines += ["", "QEMU timing is the host's.", ""]
    text = "\n".join(lines)
    open(os.path.join(out, "results.md"), "w").write(text)
    print(text)
    ok = all(ok for _, ok in cs)
    print("run_hmi:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
