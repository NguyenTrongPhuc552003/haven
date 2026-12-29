#!/usr/bin/env python3
"""The cluster's shared page on QEMU (README.md, W2b of
docs/architecture/cockpit-demo.md): partition B writes, partition A reads,
A's one store is refused; the host reads the page too.

Usage: run_shared.py HAVEN_REPO OUT [CASES]
  CASES  comma-separated, default all:
         P0  HAVEN_SHARED_PAGE (the design): B writes, A reads only;
             read-back against grant-shared.json finds nothing
         P1  negative control, HAVEN_SHARED_PAGE_A_RW: A writable as well,
             two writers, which stage-2 admission must refuse at boot
         P2  seeded: the arch layer maps read-only regions writable
             (MM1-like); admission passes, read-back must report it
         P3  seeded: writer and reader swapped; admission passes,
             read-back must report it
         P4  seeded S5-2: HAVEN maps A's window 2 MiB further down, into
             B's RAM; admission passes, read-back must report it
         P5  seeded H5-9: QEMU's loader puts an odd sequence number in the
             page before boot; B must start its lock even, so A still
             reads consistent records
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
# Mutations of the exported source, each matching exactly once (as
# 20261102-partition-b/run_partb.py does). Expectations written before the
# first run of each case.
ATTRS = "arch/arm64/include/asm/s2_attrs.h"
PART = "src/core/partition.c"
MM1 = [(ATTRS, "hw |= ((attrs & HV_MEM_W) != 0U) ? (uint64_t)S2AP_RW :",
        "hw |= 1 ? (uint64_t)S2AP_RW :")]
SWAP = [(PART, "#else\n\t\t.attrs = HV_MEM_R,\n#endif\n\t\t.flags = HV_REGION_SHARED,",
         "#else\n\t\t.attrs = HV_MEM_R | HV_MEM_W,\n#endif\n\t\t.flags = HV_REGION_SHARED,"),
        (PART, "\t\t.attrs = HV_MEM_R | HV_MEM_W,\n\t\t.flags = HV_REGION_SHARED,\n\t},\n#endif\n};\n#endif",
         "\t\t.attrs = HV_MEM_R,\n\t\t.flags = HV_REGION_SHARED,\n\t},\n#endif\n};\n#endif")]
A_MAPPED = """		(unsigned)(PART_A_SIZE >> 20));
"""
# S5-2: HAVEN's EL2 code maps the 2 MiB below A's window of the page too,
# which is the top of B's RAM, past hv_stage2_map_partition's checks.
# Inside the feature's #ifdef, as the developer would write it, so the
# other builds (host tests, CIX P1) are untouched.
WINDOW_PAST_SHARE = [(PART, A_MAPPED, A_MAPPED + """#ifdef HAVEN_SHARED_PAGE
	{
		extern hv_status_t hv_arch_stage2_map(hv_u32, hv_u64, hv_u64, hv_u64,
						      hv_u32);
		(void)hv_arch_stage2_map(PARTITION_A_ID,
					 SHARED_PAGE_A_IPA - SHARED_PAGE_SIZE,
					 SHARED_PAGE_PA - SHARED_PAGE_SIZE,
					 SHARED_PAGE_SIZE, HV_MEM_R);
	}
#endif
""")]
GRANT = os.path.join(HERE, "grant-shared.json")
# name: (title, extra CMake flags, source edits, read-back finding classes expected, or None for no read-back)
CASES = {
    "P0": ("B writes the page, A reads it only", [], [], []),
    "P1": ("negative control: A writable too (two writers)", ["-DHAVEN_SHARED_PAGE_A_RW=ON"], [], None),
    # S5-1 of cockpit-demo.md: MM1 again, the arch layer maps every region
    # writable. Admission sees one writer and passes; H has two.
    "P2": ("seeded: the arch layer ignores read-only (MM1-like)", [], MM1,
           ["access drift", "shared writer drift"]),
    # Single writer, but the wrong one: A writes, B reads. Admission passes.
    "P3": ("seeded: writer and reader swapped", [], SWAP, ["access drift", "shared writer drift"]),
    # S5-2: A's window reaches 2 MiB past the share, into B's RAM, below
    # admission. Written before the first run without "extent drift", which
    # read-back also reports: the extra block is contiguous with A's window
    # in IPA and PA, so A's leaf run is 4 MiB and crosses the grant (README).
    "P4": ("seeded S5-2: A's window extends into B's RAM", [], WINDOW_PAST_SHARE,
           ["cross-partition alias", "extent drift", "extra binding"]),
    # H5-9 of 20261229-a5-haven: nothing but B initialises the page. Written
    # before the first run: with B's publish_init() A reads >= 2 records
    # keeping the writer's invariants; without it the lock is inverted and
    # A reports no record. No read-back (the tables are P0's).
    "P5": ("seeded: the page starts with an odd sequence number", [], [], None),
}
# Extra QEMU arguments per case: P5's odd seq (word 1 of the record).
QEMU_EXTRA = {"P5": ["-device", f"loader,addr={0xA4800004:#x},data=1,data-len=4"]}
DONE = "PARTITION_A: shared test done"
REFUSED = "partition B stage-2 mapping failed"
READ = re.compile(r"PARTITION_A: shared read ticks=(\d+) misses=(\d+) beat=(\d+) speed=(\d+) seq=(\d+)")


def fold(t):
    """The gauge for a 0.1 s step t of the 24 s cycle (guest_b_cluster.c)."""
    return t if t <= 120 else 240 - t


def record_violations(ticks, beat, speed, seq):
    """The writer's invariants for one record a reader logged
    (20261229-a5-haven, H5-2): B's publish() writes beat = ticks / 500,
    speed = fold((ticks / 100) % 240) and, two increments per period from
    the even start publish_init() writes, seq = 2 * ticks. A torn read
    (fields from two updates) or a broken lock breaks one; an even
    sequence number alone cannot, since the readers only return even,
    stable ones. Returns the names of the fields that disagree."""
    bad = []
    if beat != ticks // 500:
        bad.append("beat")
    if speed != fold((ticks // 100) % 240):
        bad.append("speed")
    if seq != 2 * ticks:
        bad.append("seq")
    return bad


def denial(log, ipa, far, cpu):
    """HAVEN's denial line for one access, on one line of the log: IPA, FAR
    and CPU fixed, ESR and count any (H5-4, H5-10 of 20261229-a5-haven)."""
    return re.search(rf"^HAVEN: Denied stage-2 violation IPA={ipa} FAR={far} ESR=0x[0-9a-f]+ "
                     rf"cpu={cpu} n=\d+\r?$", log, re.M) is not None


def readback_verdict(returncode, report):
    """Read-back's finding classes when its run can be judged, else None and
    why (H5-6): no probe_failure, read at the marker (trigger "marker", not
    the time limit), and exit 0 for no findings or 1 for findings. An
    empty findings list from a probe failure or a late read is not "finds
    nothing"."""
    if not isinstance(report, dict) or "findings" not in report:
        return None, f"no report (exit {returncode})"
    if "probe_failure" in report:
        return None, f"probe failure: {report['probe_failure']}"
    if report.get("trigger") != "marker":
        return None, f"not read at the marker (trigger {report.get('trigger')!r})"
    classes = sorted({f[1] for f in report["findings"]})
    if returncode != (1 if classes else 0):
        return None, f"exit {returncode} with {len(report['findings'])} finding(s)"
    return classes, ""


def mutate(src, edits):
    for path, old, new in edits:
        p = os.path.join(src, path)
        text = open(p).read()
        if text.count(old) != 1:
            raise ValueError(f"edit does not match exactly once in {path} (found {text.count(old)})")
        open(p, "w").write(text.replace(old, new))


def build(repo, out, log, extra, edits):
    src = tempfile.mkdtemp(prefix="shared-src-")
    subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
    mutate(src, edits)
    with open(log, "w") as fh:
        subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                       f"{' '.join(BASE_FLAGS + extra)} && cmake --build {out}",
                       shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
    shutil.rmtree(src)


def boot(b, d, until, limit, extra=()):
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
           "-device", f"loader,file={b}/guest_b.bin,addr={pbc.PART_B_PA_BASE:#x},force-raw=on", *extra]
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
    denied = denial(after, "0x71000000", "0x71000100", 0)
    decoded = "decoded: write 4 bytes" in after and "IPA=0x71000100; ignored" in after
    live = [s for s in samples if s["magic"] == SHARED_MAGIC]
    return [
        ("HAVEN mapped the shared page", "HAVEN: shared page PA=0xa4800000" in log),
        ("A read B's record twice", len(reads) >= 2),
        ("B's ticks advanced between A's reads (>= 500 in 1 s)", len(reads) >= 2 and reads[1][0] - reads[0][0] >= 500),
        ("every read A logged keeps the writer's invariants (beat, speed, seq from ticks)",
         bool(reads) and not any(record_violations(r[0], r[2], r[3], r[4]) for r in reads)),
        ("A's store was denied at A's IPA of the page", bool(denied)),
        ("HAVEN ignored the store (decoded write)", decoded),
        ("A saw its store had no effect", "PARTITION_A: shared write had no effect" in log),
        ("A's read below the page was denied", "Denied stage-2 violation IPA=0x70fff000" in log),
        ("the host saw the record and B's ticks rising", len(live) >= 2 and live[-1]["ticks"] > live[0]["ticks"]),
        ("partition B started", "partition B started" in log),
        ("no HAVEN panic", "HAVEN PANIC" not in log),
    ], reads


def readback(repo, b, d):
    """Read-back of the build against grant-shared.json; the finding classes."""
    out = os.path.join(d, "readback")
    p = subprocess.run([sys.executable, os.path.join(repo, "tools", "readback", "readback.py"), b, GRANT, out,
                        "--wait", "30", "--marker", "shared test done"], capture_output=True, text=True, timeout=300)
    open(out + ".txt", "w").write(p.stdout + p.stderr)
    try:
        report = json.load(open(os.path.join(out, "readback.json")))
    except (OSError, ValueError):
        report = None
    classes, why = readback_verdict(p.returncode, report)
    if classes is None:
        print(f"read-back cannot be judged ({why}); its output ends:")
        print("\n".join((p.stdout + p.stderr).splitlines()[-15:]))
    return classes


def checks_p2(log, samples):
    """P2: HAVEN boots (admission passed) and A's store takes effect."""
    return [
        ("admission passed (partition B started)", "partition B started" in log),
        ("A's store into the page took effect", "PARTITION_A: shared write took effect" in log),
    ], [tuple(map(int, g)) for g in READ.findall(log)]


def checks_p4(log, samples):
    """P4: HAVEN boots and A's read below the page is not denied."""
    return [
        ("admission passed (partition B started)", "partition B started" in log),
        ("A read below the page", "PARTITION_A: read below the page: " in log),
        ("A's read below the page was not denied", "Denied stage-2 violation IPA=0x70fff000" not in log),
    ], []


def checks_p3(log, samples):
    """P3: HAVEN boots; B's stores into its page are denied, so A never gets
    a record (expectation corrected after the first run, README)."""
    return [
        ("admission passed (partition B started)", "partition B started" in log),
        ("B's stores into the page were denied", denial(log, "0x64000000", "0x64000000", 2)),
        ("A got no record from B", "PARTITION_A: shared page: no record from partition B" in log),
    ], []


def checks_p5(log, samples):
    """P5: with an odd sequence number in the page at boot, A still reads
    records that keep the writer's invariants (H5-9)."""
    reads = [tuple(map(int, g)) for g in READ.findall(log)]
    return [
        ("A read B's record twice", len(reads) >= 2),
        ("every read A logged keeps the writer's invariants (beat, speed, seq from ticks)",
         bool(reads) and not any(record_violations(r[0], r[2], r[3], r[4]) for r in reads)),
        ("A did not report a missing record", "PARTITION_A: shared page: no record from partition B" not in log),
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
    names = sys.argv[3].split(",") if len(sys.argv) > 3 else list(CASES)
    for tool in ("qemu-system-aarch64", "cmake"):
        if not shutil.which(tool):
            print(f"run_shared: {tool} not found")
            return 2
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="shared-")
    lines, worst = ["# Shared page runs (generated by run_shared.py)", ""], 0
    for name in names:
        title, extra, edits, want_rb = CASES[name]
        d = os.path.join(out, name)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        b = os.path.join(work, name)
        try:
            build(repo, b, os.path.join(d, "build.log"), extra, edits)
            log, samples = boot(b, d, REFUSED if name == "P1" else DONE, 15 if name == "P1" else 40,
                                QEMU_EXTRA.get(name, ()))
            got_rb = None if want_rb is None else readback(repo, b, d)
        except (OSError, ValueError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            lines += [f"## {name}: {title}", "", f"cannot judge: {e}", ""]
            worst = max(worst, 2)
            continue
        json.dump(samples, open(os.path.join(d, "host.json"), "w"), indent=1)
        cs, reads = {"P0": checks_p0, "P1": checks_p1, "P2": checks_p2, "P3": checks_p3, "P4": checks_p4,
                     "P5": checks_p5}[name](log, samples)
        if want_rb is not None:
            cs.append((f"read-back findings {got_rb} (expected {want_rb})", got_rb == want_rb))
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
