# Does the emulated GIC's one lock make partition A's vCPUs wait? (design)

**Status:** design and expectations, 2026-12-06, before the probe.
Owner-approved 2026-12-06: "Approve" (measure the shared lock of the
emulated GIC with two and three vCPUs before deciding whether to split
it). Labels: **[F]** fact, **[I]** inference, **[P]** proposal, **[?]**
open.

## The question

Partition A's emulated GIC is served under one spinlock,
`part_a_gic_lock` in `src/core/partition.c`: every trapped access by any
of A's vCPUs to the distributor or to any redistributor frame takes it
[F]. `docs/architecture/multi-vcpu.md` lists it as a limit, and the plan
says split it (one distributor model per partition, one redistributor
per vCPU) only if contention shows up (`20261205-partition-stop`, "Why
this limit first"). This record measures that contention before anyone
splits anything.

## What is measured

A probe build (never merged; `probe_lock.py` patches a scratch copy)
wraps the two lock sites. Per physical CPU it counts:

- `acq`: acquisitions, `contended`: acquisitions that found the lock held
  (a failed `hv_spin_trylock` first);
- `wait`: generic-timer ticks from the attempt to the acquisition, and the
  largest single wait; `hold`: ticks from acquisition to release, and the
  largest;
- `span`: ticks from the CPU's first acquisition to the report.

HAVEN prints the counts when the partition stops (Linux's power-off, PSCI
SYSTEM_OFF), before CPU 0's stop line. Workload: the free boot of
`../20261112-multi-vcpu-n/run_n.py` (Linux from the pinned ELMOS SDK,
KDAL's tests from its `kunit-init.c`, power-off), N = 2 and N = 3, 26
boots each (two CI shards of 13), qemu-psci, `cortex-a72`, `-smp 4`.

## Expectations

| Row | Check | Expected |
| - | - | - |
| G1 | the probe runs | every boot prints one PROBE-LOCK line per vCPU's CPU and reaches KDAL's demand and the stop line; the counts are read in all 52 boots |
| G2 | contention | under 1% of acquisitions find the lock held, per N, summed over boots [P] |
| G3 | waiting | the ticks spent waiting are under 0.1% of `span`, per CPU, in every boot [P] |
| G4 | worst case | the largest single wait is under 100 us [P] |

**Decision rule, fixed now:** if G2 and G3 hold for N = 2 and N = 3, the
lock stays, the limit is closed as measured, and the board run at G3
measures it again with 8 vCPUs (a G3 row). If either fails, a design
record for the split follows, with these numbers as its baseline.

## Limits known now

- QEMU's TCG runs each vCPU in a host thread; its timer follows the host
  clock, and a host thread can be descheduled while holding the lock, so
  QEMU over-reports waits and holds compared with hardware [I]. A pass
  here is therefore a stronger result than a fail would be.
- The counter ticks at QEMU's 62.5 MHz (16 ns) [F, virt's CNTFRQ]; holds
  shorter than a tick count as 0 or 1.
- One workload: boot, KDAL's tests, power-off. A guest that hammers the
  distributor (affinity changes, many SPIs) is not in it.
- The instrumentation adds two counter reads and a trylock to each
  access; it cannot make contention look smaller than it is, only add a
  little hold time [I].

## Deviation found in the first run (47621538784), before the second

1. **No counts were read.** All 52 boots reached KDAL's demand and the
   stop line, but no PROBE-LOCK line matched [F]. The probe printed with
   `%llu`, and HAVEN's `hv_printk` takes one `l` only
   (`src/common/printk.c`), so the numbers did not print as digits and the
   parser found none [F, from the source; the UART logs stayed in the run's
   workspace]. The probe now prints with `%lu`, which `hv_printk` reads as
   64 bits; rows G1 to G4 are judged on the second run only.

## Results (2026-12-06)

Run 47622110774 on `probe/gic-lock` at `dcfecd1` (`main` at `d85cfac` with
the format fix, plus the probe workflow), two shards of 13 boots per N.
Counter frequency 62.5 MHz; each CPU's span (first acquisition to the
report) was 0.92 to 1.63 s [F].

| Row | Result |
| - | - |
| G1 | **Holds.** 52 of 52 boots reached KDAL's demand and the stop line with one PROBE-LOCK line per vCPU's CPU (CPUs 0 and 1 for N = 2; 0, 1 and 3 for N = 3, CPU 2 being partition B's) [F]. |
| G2 | **Holds.** No acquisition found the lock held: 0 of 3354 (N = 2) and 0 of 4290 (N = 3) [F]. |
| G3 | **Holds.** Waiting was at most 0.0079% (N = 2) and 0.0132% (N = 3) of a CPU's span in any boot; 0.0038% and 0.0034% over all boots [F]. |
| G4 | **Does not hold for N = 3.** The largest single wait was 36.4 us (N = 2) and 125.8 us (N = 3) [F]. With no contended acquisition at all, these are uncontended trylocks plus two counter reads that took that long, which under TCG means the host thread was descheduled between the reads, not that a vCPU waited for another [I]. G4 measured the emulator, not the lock. |

Other measurements [F]: each vCPU took the lock 31 to 101 times in a
whole boot (CPU 0 91 to 101, the others 31 to 40); the lock was held for
0.029% (N = 2) and 0.020% (N = 3) of the span, the longest hold 114.6 us
and 128.4 us.

### Decision (by the rule fixed before the run)

G2 and G3 hold for N = 2 and N = 3, so **the lock stays**: the limit is
closed as measured for QEMU, and the board run at G3 measures it again
with 8 vCPUs (a G3 row in the records). Why the lock does not matter
here [I]: Linux reaches the emulated distributor and redistributors about
a hundred times per vCPU per boot, mostly while it sets the GIC up; the
per-interrupt work (acknowledge, end of interrupt, SGIs) goes through the
CPU interface's system registers, which HAVEN does not trap behind this
lock. A guest that reconfigures SPIs often would load the lock more; that
workload is not measured.

### What this does not show

- The board: 8 vCPUs, real caches and no host scheduler. TCG over-reports
  waits and holds [I], so the board numbers should be lower per access,
  but more vCPUs make collisions more likely.
- Workloads other than boot, KDAL's tests and power-off.
