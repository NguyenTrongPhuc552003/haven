#!/usr/bin/env python3
"""The cluster's shared page on QEMU (README.md, W2b of
docs/architecture/cockpit-demo.md): partition B writes, partition A reads,
A's one store is refused; the host reads the page too.

Usage: run_shared.py HAVEN_REPO OUT [CASES]
  CASES  comma-separated, default P0,P1:
         P0  HAVEN_SHARED_PAGE (the design): B writes, A reads only
         P1  negative control, HAVEN_SHARED_PAGE_A_RW: A writable as well,
             two writers, which stage-2 admission must refuse at boot
Each case builds HAVEN from the repository's HEAD (git archive) for
qemu-psci with HAVEN_GUEST_B_CLUSTER, HAVEN_PART_B_BUDGET_OFF and
HAVEN_SHARED_PAGE, and boots the bare-metal partition A (guest_a) beside B.

Writes OUT/<case>/uart.log, OUT/<case>/host.json and OUT/results.md; exits 0
when every case passes, 1 when one fails, 2 when it cannot judge.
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
    "pbc", os.path.join(HERE, "..", "..", "..", "..", "scripts", "qemu", "partition-b-check.py"))
pbc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pbc)

SHARED_PA = 0xA4800000  # SHARED_PAGE_PA, src/platform/qemu-virt/memory.h
SHARED_MAGIC = 0x48564E53
SFIELDS = ("magic", "seq", "ticks", "misses", "beat", "speed_kmh")
BASE_FLAGS = ["-DHAVEN_GUEST_B_CLUSTER=ON", "-DHAVEN_PART_B_BUDGET_OFF=ON", "-DHAVEN_SHARED_PAGE=ON"]
CASES = {
    "P0": ("B writes the page, A reads it only", []),
    "P1": ("negative control: A writable too (two writers)", ["-DHAVEN_SHARED_PAGE_A_RW=ON"]),
}
DONE = "PARTITION_A: shared test done"
REFUSED = "partition B stage-2 mapping failed"
READ = re.compile(r"PARTITION_A: shared read ticks=(\d+) misses=(\d+) beat=(\d+) speed=(\d+) seq=(\d+)")


def build(repo, out, log, extra):
    src = tempfile.mkdtemp(prefix="shared-src-")
    subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
    with open(log, "w") as fh:
        subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                       f"{' '.join(BASE_FLAGS + extra)} && cmake --build {out}",
                       shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
    shutil.rmtree(src)


def boot(b, d, until, limit):
    """Boot b's images; poll the host's view of the page; stop once `until`
    is in the UART log or after limit seconds. Returns (log, host samples)."""
    uart = os.path.join(d, "uart.log")
    sock = os.path.join(tempfile.gettempdir(), f"shared-{os.getpid()}.sock")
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
    samples, log = [], ""
    try:
        t0 = time.time()
        while not os.path.exists(sock) and time.time() - t0 < 10 and q.poll() is None:
            time.sleep(0.05)
        m = pbc.QMP(sock)
        while time.time() - t0 < limit and q.poll() is None:
            rec = dict(zip(SFIELDS, (m.read32(SHARED_PA + 4 * i) for i in range(len(SFIELDS)))))
            samples.append({"t": round(time.time() - t0, 2), **rec})
            log = open(uart, errors="replace").read() if os.path.exists(uart) else ""
            if until in log:
                break
            time.sleep(0.5)
        time.sleep(0.5)
    finally:
        q.kill()
        q.wait()
        if os.path.exists(sock):
            os.remove(sock)
    return open(uart, errors="replace").read() if os.path.exists(uart) else "", samples


def checks_p0(log, samples):
    reads = [tuple(map(int, g)) for g in READ.findall(log)]
    after = log.split("PARTITION_A: shared write attempted", 1)[1] if "shared write attempted" in log else ""
    denied = re.search(r"Denied stage-2 violation IPA=0x71000000 FAR=0x71000100 .*cpu=0", after)
    decoded = "decoded: write 4 bytes" in after and "IPA=0x71000100; ignored" in after
    live = [s for s in samples if s["magic"] == SHARED_MAGIC]
    return [
        ("HAVEN mapped the shared page", "HAVEN: shared page PA=0xa4800000" in log),
        ("A read B's record twice", len(reads) >= 2),
        ("B's ticks advanced between A's reads (>= 500 in 1 s)", len(reads) >= 2 and reads[1][0] - reads[0][0] >= 500),
        ("A's reads were consistent (even sequence numbers)", bool(reads) and all(r[4] % 2 == 0 for r in reads)),
        ("A's store was denied at A's IPA of the page", bool(denied)),
        ("HAVEN ignored the store (decoded write)", decoded),
        ("A saw its store had no effect", "PARTITION_A: shared write had no effect" in log),
        ("the host saw the record and B's ticks rising", len(live) >= 2 and live[-1]["ticks"] > live[0]["ticks"]),
        ("partition B started", "partition B started" in log),
        ("no HAVEN panic", "HAVEN PANIC" not in log),
    ], reads


def checks_p1(log, samples):
    return [
        ("admission refused partition B (two writers)", REFUSED in log and "HAVEN PANIC" in log),
        ("partition B never started", "partition B started" not in log),
        ("B never wrote the page (host view)", all(s["magic"] != SHARED_MAGIC for s in samples)),
    ], []


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    names = sys.argv[3].split(",") if len(sys.argv) > 3 else ["P0", "P1"]
    for tool in ("qemu-system-aarch64", "cmake"):
        if not shutil.which(tool):
            print(f"run_shared: {tool} not found")
            return 2
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="shared-")
    lines, worst = ["# Shared page runs (generated by run_shared.py)", ""], 0
    for name in names:
        title, extra = CASES[name]
        d = os.path.join(out, name)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        b = os.path.join(work, name)
        try:
            build(repo, b, os.path.join(d, "build.log"), extra)
            log, samples = boot(b, d, DONE if name == "P0" else REFUSED, 40 if name == "P0" else 15)
        except (OSError, ValueError, subprocess.CalledProcessError) as e:
            lines += [f"## {name}: {title}", "", f"cannot judge: {e}", ""]
            worst = max(worst, 2)
            continue
        json.dump(samples, open(os.path.join(d, "host.json"), "w"), indent=1)
        cs, reads = (checks_p0 if name == "P0" else checks_p1)(log, samples)
        lines += [f"## {name}: {title}", ""] + [f"- {'ok  ' if ok else 'FAIL'} {label}" for label, ok in cs]
        for r in reads:
            lines.append(f"- A read: ticks {r[0]}, misses {r[1]}, beat {r[2]}, speed {r[3]} km/h, seq {r[4]}")
        lines.append("")
        if not all(ok for _, ok in cs):
            worst = max(worst, 1)
    lines += ["QEMU timing is the host's; the numbers show the page is live, not real-time behaviour.", ""]
    text = "\n".join(lines)
    open(os.path.join(out, "results.md"), "w").write(text)
    print(text)
    shutil.rmtree(work, ignore_errors=True)
    print("run_shared:", {0: "PASS", 1: "FAIL", 2: "CANNOT JUDGE"}[worst])
    return worst


if __name__ == "__main__":
    sys.exit(main())
