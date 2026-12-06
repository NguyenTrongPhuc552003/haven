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
