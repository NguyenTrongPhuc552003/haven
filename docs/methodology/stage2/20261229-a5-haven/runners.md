# A5 audit, cockpit guests and runners (H5-2, H5-6, H5-9, H5-10, H5-11, H5-12, GPIO phase)

Status: done 2026-12-29 (branch `a5-haven-runners`). Findings from the
independent read-only audit of HAVEN at 6cdceb0, fixed on top of f722c1e,
plus one item the main session added on 2026-12-29 (the GPIO sampling
phase, last section). The EL2 fixes and the tools fixes of the same audit
have their own records here (`tcb.md`, `tools.md`).

Tags: [F] fact read from the tree or a run, [I] inference, [A] assumption.

Unit tests of the runners' check functions, on crafted logs and reports, no
QEMU: `test_runner_checks.py` in this folder, run by CI's quality-gate job
(step "The cockpit runners' checks on crafted logs"):
`python3 -m unittest discover -s docs/methodology/stage2/20261229-a5-haven -p "test_*.py" -v`.
Against the runners of f722c1e (copied beside the test) it gives 3
failures and 14 errors (missing functions); with this branch 18 of 18 pass.

## H5-2: "consistent (even sequence numbers)" could not fail (medium)

**What was wrong [F].** `run_shared.py` P0 and `run_hmi.py` judged A's reads
by `seq % 2 == 0`, but both readers (`guest_a_shared.c`, `hmi-init.c`) only
return a record whose sequence number was even and unchanged, so the check
held for every logged read, torn or not.

**Fix.** `record_violations(ticks, beat, speed, seq)` in `run_shared.py`
checks the writer's invariants from `guest_b_cluster.c`'s `publish()`:
beat = ticks / 500, speed = fold((ticks / 100) mod 240) (t if t <= 120,
else 240 - t), seq = 2 x ticks (two increments per period from the even
start of H5-9). P0 and `run_hmi.py` (which loads it) apply it to every
logged read.

**Test.** `WriterInvariants`: records `publish()` would write pass for
ticks from 1 to 1234567; a beat, speed or seq from another update fails;
`checks_p0()` and `run_hmi.checks()` fail on a log with one torn line whose
sequence number is even.

**Expected / observed [F].** The new tests fail on the old runners (missing
function) and pass now. `run_shared.py` on this branch: P0 passes the new
check (reads ticks 1 / seq 2 and ticks 751 / seq 1502).

## H5-6: read-back's empty findings counted without its exit status (low)

**What was wrong [F].** `run_shared.py` and `run_gpio.py` took the finding
classes from `readback.json` and ignored read-back's exit status, its
`probe_failure` key and its `trigger`. `readback.py` writes `findings: []`
with `probe_failure` and exits 2 on a probe failure, and with
`trigger` "time limit (...)" it reads and judges the tables at an unknown
moment; both passed as "read-back finds nothing".

**Fix.** `readback_verdict(returncode, report)` in `run_shared.py`, used by
both runners: classes only when there is no `probe_failure`, `trigger` is
"marker" and the exit is 0 with no findings or 1 with findings; otherwise
the run cannot be judged (run_shared: the read-back check fails; run_gpio:
the case is "cannot judge").

`tools/campaign/cockpit.py` [F]: its M6 goes through `run_case.m6_verdict`,
which already maps exit 0 to pass, exit 1 with findings to finding, exit 2
to error with the `probe_failure` text, anything else to error. So the
defect of the finding (a probe failure passing) is not there; it was left
unchanged. It does not check `trigger` either: an M6 read at the time limit
counts. Not changed here, because `m6_verdict` serves every campaign
scenario (some trigger by breakpoint or EL3 timer, not marker) and the
campaign's evaluation run was in progress; open for the main session.

**Test.** `ReadbackVerdict`: clean run, findings, probe failure, time-limit
trigger, exit and findings disagreeing, no report.

**Observed [F].** Tests pass; in the local runs below every case's report
had `trigger` "marker" and an exit that agreed with its findings.

## H5-9: nothing initialised the shared page's sequence number (low; medium for the board)

**What was wrong [F].** `publish()` increments `seq` as found. Nothing
writes the page before B's first period; QEMU's RAM is zero, the board's
need not be, and an odd start inverts the lock: at rest seq is odd, so a
reader only accepts a record during an update.

**Fix.** `publish_init()` in `guest_b_cluster.c` writes magic = 0 and
seq = 0 with a `dmb ishst` before B arms its timer.

**Test.** New case P5 of `run_shared.py`: QEMU's loader writes 1 at the
page's seq word (PA 0xA480_0004) before boot; A must read two records that
keep the writer's invariants and never report a missing record.

**Expected (written in the case table before the first run).** With
`publish_init()` P5 passes; with the old guest A gets fewer records.

**Observed [F].** This branch: P5 passes (reads ticks 1 / seq 2 and ticks
657 / seq 1314). Old `guest_b_cluster.c` in a scratch clone: P5 FAIL, "A read
B's record twice" (one read only, ticks 6241 / seq 12482: a read taken in
the middle of an update, about 6 s after B started, that happened to be
complete).

## H5-10: weak K0 threshold and a two-substring GPIO denial (low)

**What was wrong [F].** `run_crash.py` K0 required 1 period after the panic
(CI measured about +890 in 3 s), so a loop that stalls after one period
passes. `run_gpio.py` judged the GPIO denial by
`"Denied stage-2 violation IPA=0x9030000" in after and "cpu=0" in after`,
two substrings that may come from two lines.

**Fix.** K0 needs 200 periods. `denial(log, ipa, far, cpu)` in
`run_shared.py` matches one whole line
`HAVEN: Denied stage-2 violation IPA=<ipa> FAR=<far> ESR=0x... cpu=<cpu> n=...`;
used by run_gpio (IPA 0x9030000, FAR 0x9030400, CPU 0) and by run_shared P0
(0x71000000, 0x71000100, CPU 0) and P3 (0x64000000, 0x64000000, CPU 2).
`run_hmi.py` matches one anchored line with IPA 0x71000000 and any FAR,
because the FAR is Linux's virtual address of its mapping. These match
H5-4's log line (`tcb.md`) when the IPA comes from AT, and fail on
`IPA=unknown`.

**Test.** `Denials` (one line passes; the IPA on one line and "cpu=0" on
another fails, where the old check passed; other FAR or `IPA=unknown`
fails) and `CrashK0` (890 passes, 1 and 150 fail).

**Observed [F].** Tests pass. `run_gpio.py` G0 and G1 pass on this branch;
`run_crash.py` and `run_hmi.py` need the SDK kernel and run only in CI.

## H5-11: lateness overflow and silent miss capping in the cluster loop (low)

**What was wrong [F].** `ns = late * 1000000000ULL / cluster_freq` wraps
after about 18.4 s of lateness at a 1 GHz counter; `misses` added at most
0xffff per period without saying so.

**Fix.** `tests/demos/guest_cluster_time.h`: `cluster_ticks_to_ns()`
(whole seconds, then the remainder) and `cluster_add_misses()` (every
skipped period counts; saturates at 0xffffffff and sets a flag). The
record's former `pad` word is `misses_sat` (1 once misses saturated; the
layout and `run_crash.py`'s 12 read fields are unchanged).

**Test.** `tests/unit/test_cluster_time.c` (ctest `test_cluster_time`,
`scripts/dev/test.sh`): exact small values at 1 GHz and 62.5 MHz; 18.5 s at
1 GHz gives 18.5e9 ns where the old expression does not (asserted in the
test); an hour at 62.5 MHz; misses beyond 0xffff in one period, saturation
and its flag.

**Observed [F].** Passes. The cluster builds and runs P0 to P5 above.

## H5-12: the HMI's /dev/mem mapping on the board (documentation)

**What was wrong [I].** `../20261229-linux-hmi/README.md` said only that the
board's mapping must be coherent. arm64 Linux maps a `/dev/mem` PFN outside
the memory map as Device memory (`phys_mem_access_prot()`,
`arch/arm64/mm/mmap.c`), while B writes Normal write-back: the HMI can read
memory that B's cache has not written back.

**Fix.** The README now says so and names the two board options: B cleans
the record's line after each update, or a `reserved-memory` node and a
driver with a cacheable mapping. The first is in `guest_b_cluster.c` behind
`GUEST_SHARED_CLEAN` (CMake option `HAVEN_SHARED_PAGE_CLEAN`, off): one
`dc cvac` on the record (24 bytes at the page start, one cache line) and a
`dsb ish` at the end of `publish()`. HAVEN does not trap it (HCR_EL2.TPCP
is not set, `HCR_HAVEN_DEFAULT`) [F].

**Test / observed [F].** Built with the option: `guest_b.elf` holds one
`dc cvac`; booted with run_shared's P0 checks: 11 of 11 pass (QEMU models
no caches, so this shows only that it is harmless there). The board effect
is not tested here.

## GPIO sampling phase (item added by the main session, 2026-12-29)

**What was wrong [F].** `run_gpio.py` and `tools/campaign/cockpit.py`
switched their samples from "before" to "after" A's store when
"PARTITION_A: GPIO poke done" appeared, but A prints that after the store.
In G1, where the store lands, the last "before" samples could already read
GPIODIR 0 and "B drove its pins before A's store" failed at random (CI,
PR #341, G1).

**Fix.** `advance()` in `run_gpio.py`, also used by `cockpit.py`: "after"
starts at the first log read that shows "PARTITION_A: GPIO write
attempted", which A prints before the store, and each loop reads the pins
first and then the log that labels them. A sample labelled "before" was
therefore read before A printed that line, so before the store. The 3 s
after-window starts at the same log read (one anchor; the store follows the
line at once, so starting at "poke done" would add nothing).

**Test.** `GpioPhase`: the write line switches to "after" while "poke done"
is not yet in the log; no switch without it; the after-window keeps its
start.

**Observed [F].** Tests pass; `run_gpio.py` on this branch: G0 and G1 pass
(263 and 259 samples before the store, 141 after). `cockpit.py` imports and
the campaign's unit tests pass; its QEMU boot loop was not run here.

## Local runs of this branch (QEMU, cortex-a72, a two-core host) [F]

- `run_shared.py`: PASS, P0 to P5.
- `run_gpio.py`: PASS, G0 and G1 (before and after the phase change).
- `python3 tools/gate/gate.py pre-push`: PASS (new CRITICAL or MAJOR 0).
- Host: `test_cluster_time` passes under ctest and `scripts/dev/test.sh`.
