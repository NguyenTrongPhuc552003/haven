#!/usr/bin/env python3
"""Crash containment on QEMU (README.md): Linux in partition A on two vCPUs
crashes while partition B runs its 1 kHz "cluster" loop; B must keep running.

Usage: run_crash.py HAVEN_REPO IMAGE OUT [CASES]
  IMAGE  the SDK kernel Image (as for run_n.py)
  CASES  comma-separated, default K1,K0:
         K1  partition B without a budget (HAVEN_PART_B_BUDGET_OFF), the
             cockpit configuration
         K0  partition B with HAVEN's default budget (2 ms per 10 ms)
Both cases build HAVEN from the repository's HEAD (git archive) for
qemu-psci with HAVEN_PART_A_VCPUS=2 and HAVEN_GUEST_B_CLUSTER=ON, and
partition A's /init is crash-init.c, which also runs the same loop as a
Linux process (configuration C0) until the crash.

Writes OUT/<case>/uart.log, status.json and OUT/results.md; exits 0 when
every check of every case passes, 1 when one fails, 2 when it cannot judge
(tools missing, QEMU or QMP failed before the checks).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_SCRIPTS = os.path.join(HERE, "..", "..", "..", "..", "scripts", "qemu")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_DEPS = {}


def deps():
    """run_n.py and partition-b-check.py from the repository, loaded on first
    use, so the R1 demo bundle can import this file for observe() and
    report() alone (scripts/release/demo/run-scene-d2.py)."""
    if not _DEPS:
        _DEPS["runn"] = load("runn", os.path.join(HERE, "..", "20261112-multi-vcpu-n", "run_n.py"))
        _DEPS["pbc"] = load("pbc", os.path.join(REPO_SCRIPTS, "partition-b-check.py"))
    return _DEPS["runn"], _DEPS["pbc"]

CLUSTER_MAGIC = 0x48564E43
CFIELDS = ("magic", "state", "ticks", "misses", "late_max_ns", "late_lt10us",
           "late_lt100us", "late_lt1ms", "late_lt10ms", "late_ge10ms",
           "period_ns", "beat")
CASES = {
    # name: (title, CMake flags, periods B must handle in the window after the panic)
    "K1": ("partition B without a budget", ["-DHAVEN_PART_B_BUDGET_OFF=ON"], 1000),
    # K0: about +890 in 3 s in CI (2026-12-29); 200 tells a stall after the
    # first periods from a throttled but live loop (20261229-a5-haven, H5-10)
    "K0": ("partition B with the default budget, 2 ms per 10 ms", [], 200),
}
UP, CRASH = "CRASH-INIT: up", "CRASH-INIT: crashing partition A"
PANIC = "Kernel panic - not syncing"
SYSRQ = "sysrq: Trigger a crash"  # the kernel's own line for the requested crash
WINDOW_S = 3.0  # B is sampled this long before and after the panic
LIMIT_S = int(os.environ.get("CRASH_LIMIT_S", "150"))


def build_for(extra):
    def build(repo, out, log, n):
        src = tempfile.mkdtemp(prefix="crash-src-")
        subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
        flags = " ".join(["-DHAVEN_GUEST_B_CLUSTER=ON"] + extra)
        with open(log, "w") as fh:
            subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                           f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} {flags} "
                           f"&& cmake --build {out}", shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
        shutil.rmtree(src)
        return out
    return build


def entry(out, ino, name, mode, data=b"", rdev=(0, 0)):
    """One newc record (as KDAL's scripts/ci/mkcpio.py)."""
    name_b = name.encode() + b"\0"
    fields = [ino, mode, 0, 0, 1, 0, len(data), 0, 0, rdev[0], rdev[1], len(name_b), 0]
    hdr = b"070701" + b"".join(b"%08X" % f for f in fields)
    out.write(hdr + name_b)
    out.write(b"\0" * ((4 - (len(hdr) + len(name_b)) % 4) % 4))
    out.write(data)
    out.write(b"\0" * ((4 - len(data) % 4) % 4))


def initramfs(work):
    """WORK/initramfs.cpio: crash-init.c as /init, /dev/console, /proc."""
    init, cpio = os.path.join(work, "init"), os.path.join(work, "initramfs.cpio")
    subprocess.run(["clang", "--target=aarch64-linux-gnu", "-ffreestanding", "-nostdlib", "-static", "-O2",
                    "-fno-stack-protector", "-fuse-ld=lld", "-Wl,-e,_start", "-o", init,
                    os.path.join(HERE, "crash-init.c")], check=True)
    with open(cpio, "wb") as out:
        entry(out, 1, "dev", 0o040755)
        entry(out, 2, "dev/console", 0o020600, rdev=(5, 1))
        entry(out, 3, "proc", 0o040755)
        entry(out, 4, "init", 0o100755, open(init, "rb").read())
        entry(out, 0, "TRAILER!!!", 0)
    return cpio


def read_cluster(m, pa):
    return dict(zip(CFIELDS, (m.read32(pa + 4 * i) for i in range(len(CFIELDS)))))


def wait_for(uart, marker, proc, deadline):
    while time.time() < deadline:
        if os.path.exists(uart) and marker in open(uart, errors="replace").read():
            return True
        if proc.poll() is not None:
            return False
        time.sleep(0.2)
    return False


def sample(m, pa):
    return time.time(), read_cluster(m, pa)


def prepare_case(repo, image, cpio, work, d, extra):
    """Build one case; returns (QEMU argv with @UART@ and @QMP@, build
    directory, partition A's DTB, the cluster record's PA)."""
    runn, pbc = deps()
    runn.build = build_for(extra)
    case_work = os.path.join(work, os.path.basename(d))  # a fresh build tree per case
    os.makedirs(case_work, exist_ok=True)
    b, dtb = runn.prepare(repo, cpio, 2, d, case_work)
    cmd = runn.smp1.free_boot_cmd(b, image, dtb, cpio, runn.IPA + runn.rc.PA_OFFSET, "@UART@")
    cmd += ["-qmp", "unix:@QMP@,server=on,wait=off"]
    nm = shutil.which("aarch64-linux-gnu-nm") or shutil.which("llvm-nm")
    sym = pbc.symbol(nm, os.path.join(b, "guest_b.elf"), "guest_b_cluster")
    return cmd, b, dtb, sym - pbc.PART_B_IPA_BASE + pbc.PART_B_PA_BASE


def observe(argv, d, pa, qmp_cls, sock_dir=None):
    """Boot argv (@UART@ and @QMP@ filled in here) and sample B's cluster
    record before and after Linux's panic. Returns (samples, UART text);
    raises RuntimeError when it cannot judge."""
    uart = os.path.join(d, "uart.log")
    sock = os.path.join(sock_dir or tempfile.gettempdir(), f"crash-{os.getpid()}-{os.path.basename(d)}.sock")
    for p in (uart, sock):
        if os.path.exists(p):
            os.remove(p)
    cmd = [a.replace("@UART@", uart).replace("@QMP@", sock) for a in argv]
    with open(os.path.join(d, "qemu-cmd.txt"), "w") as fh:
        fh.write(" ".join(cmd) + "\n")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    samples = {}
    try:
        deadline = time.time() + LIMIT_S
        for _ in range(50):
            if os.path.exists(sock):
                break
            time.sleep(0.1)
        m = qmp_cls(sock)
        if not wait_for(uart, UP, proc, deadline):
            raise RuntimeError("Linux did not reach /init")
        while time.time() < deadline and read_cluster(m, pa)["magic"] != CLUSTER_MAGIC:
            time.sleep(0.2)
        samples["pre0"] = sample(m, pa)
        time.sleep(WINDOW_S)
        samples["pre1"] = sample(m, pa)
        if wait_for(uart, PANIC, proc, deadline):
            time.sleep(0.5)
            samples["post0"] = sample(m, pa)
            time.sleep(WINDOW_S)
            samples["post1"] = sample(m, pa)
    finally:
        proc.kill()
        proc.wait()
        if os.path.exists(sock):
            os.remove(sock)
    return samples, open(uart, errors="replace").read()


def run_case(repo, image, cpio, work, d, extra):
    """One case from source: (samples, UART text, record PA)."""
    argv, _, _, pa = prepare_case(repo, image, cpio, work, d, extra)
    samples, log = observe(argv, d, pa, deps()[1].QMP, work)
    return samples, log, pa


def rate(s, a, b):
    (ta, ra), (tb, rb) = s[a], s[b]
    return (rb["ticks"] - ra["ticks"]) / (tb - ta), rb["misses"] - ra["misses"]


def checks(samples, log, min_ticks):
    after = log.split(PANIC, 1)[1] if PANIC in log else ""
    beats_before = len(re.findall(r"LOOP-LINUX beat \d+", log.split(PANIC, 1)[0]))
    post = "post1" in samples
    last = samples.get("post1", samples.get("pre1"))[1]
    up_ticks = post and samples["post1"][1]["ticks"] - samples["post0"][1]["ticks"]
    return [
        ("HAVEN started partition B", "partition B started" in log),
        ("Linux reached /init", UP in log),
        ("the baseline loop ran in Linux (LOOP-LINUX beats before the crash)", beats_before >= 2),
        # The init's own line can still sit in the tty buffer when the kernel
        # panics (seen in CI 2026-12-27), so the kernel's sysrq line counts too.
        ("Linux crashed on request", (CRASH in log or SYSRQ in log) and PANIC in log),
        ("B's cluster record is present and running", last["magic"] == CLUSTER_MAGIC and last["state"] == 1),
        (f"B kept running after the panic (ticks +{up_ticks if post else '?'} in {WINDOW_S:.0f} s, "
         f">= {min_ticks})", bool(post and up_ticks >= min_ticks)),
        ("the Linux loop stopped with the kernel (no LOOP-LINUX beat after the panic)",
         bool(after) and "LOOP-LINUX beat" not in after),
        ("no HAVEN fault", "EL2 FATAL" not in log and "HAVEN PANIC" not in log.upper()),
    ], beats_before


def report(name, title, samples, log, min_ticks):
    """(Markdown lines, every check passed) for one case."""
    cs, beats = checks(samples, log, min_ticks)
    lines = [f"## {name}: {title}", ""]
    lines += [f"- {'ok  ' if ok else 'FAIL'} {label}" for label, ok in cs]
    for a, b, what in (("pre0", "pre1", "before the crash"), ("post0", "post1", "after the crash")):
        if a in samples and b in samples:
            r, miss = rate(samples, a, b)
            lines.append(f"- B {what}: {r:.0f} periods per host second, {miss} missed periods")
    last = samples.get("post1", samples.get("pre1"))[1]
    lines.append("- B lateness (whole run): max %d us; < 10 us %d, < 100 us %d, < 1 ms %d, < 10 ms %d, "
                 ">= 10 ms %d" % (last["late_max_ns"] // 1000, last["late_lt10us"], last["late_lt100us"],
                                   last["late_lt1ms"], last["late_lt10ms"], last["late_ge10ms"]))
    lines += [f"- Linux loop: {beats} beats before the crash", ""]
    return lines, all(ok for _, ok in cs)


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    repo, image, out = (os.path.abspath(x) for x in sys.argv[1:4])
    names = sys.argv[4].split(",") if len(sys.argv) > 4 else ["K1", "K0"]
    for tool in ("qemu-system-aarch64", "clang", "dtc", "cmake"):
        if not shutil.which(tool):
            print(f"run_crash: {tool} not found")
            return 2
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="crash-")
    cpio = initramfs(work)
    lines, worst = ["# Crash containment runs (generated by run_crash.py)", ""], 0
    for name in names:
        title, extra, min_ticks = CASES[name]
        d = os.path.join(out, name)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        try:
            samples, log, pa = run_case(repo, image, cpio, work, d, extra)
        except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
            lines += [f"## {name}: {title}", "", f"cannot judge: {e}", ""]
            worst = max(worst, 2)
            continue
        json.dump({k: {"t": t, **r} for k, (t, r) in samples.items()} | {"pa": pa},
                  open(os.path.join(d, "status.json"), "w"), indent=1)
        case_lines, ok = report(name, title, samples, log, min_ticks)
        lines += case_lines
        if not ok:
            worst = max(worst, 1)
    lines += ["QEMU timing is the host's: these numbers show that B runs and roughly how often, "
              "not real-time behaviour.", ""]
    text = "\n".join(lines)
    open(os.path.join(out, "results.md"), "w").write(text)
    print(text)
    shutil.rmtree(work, ignore_errors=True)
    print("run_crash:", {0: "PASS", 1: "FAIL", 2: "CANNOT JUDGE"}[worst])
    return worst


if __name__ == "__main__":
    sys.exit(main())
