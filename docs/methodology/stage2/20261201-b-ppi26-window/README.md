# PPI 26 seen disabled on one of B's CPUs (design)

**Status:** design and expectations, 2026-12-01, before any probe or
code. Owner-approved ("Approve", 2026-11-30). Results: 2026-12-01, below.

## The observation [F]

B1's P5 (`../20261128-partition-b-vcpus/`, partition B on CPUs 2 and 3):
one F2 run on the `max` CPU model at `03dfb35` also reported `("CPU 3 PPI
26", "missing interrupt binding", "granted but disabled")`, HAVEN's
budget timer. Once in ten F2 runs (once in five on `max`), never in ten
baseline runs, over two commits and both CPU models.

## What the code does [F]

On a B CPU, `partition_b_secondary_cpu_init` (`src/core/partition.c`):

1. sets up EL2 and B's stage 2;
2. reports ready (`hv_arch_cpu_report_ready`), which lets the primary log
   "CPU n ready, partition B started" and go on;
3. replays its PPIs (`hv_irq_cpu_online`);
4. starts its budget (`hv_arch_budget_start`, `arch/arm64/budget_hw.c`):
   enables PPI 26, then sets `hv_cpu_budget[cpu].active = 1`;
5. enters B (`hv_arch_start_partition`).

The primary does not wait for 3 and 4: it starts the next B CPU, then
partition A, whose "IRQ test done" is read-back's marker. A's secondary
vCPUs report ready the same way before step 3 (`partition.c`, the A
secondary path), and the order predates B1.

## Reading to test [I]

The snapshot was taken while CPU 3 was between steps 2 and 4: PPI 26 not
yet enabled. B1 starts CPU 3 after CPU 2, so CPU 3 is the last to finish,
closest to A's marker. If so, the finding is a transient, not a gap:
the CPU has not entered B yet (step 5 comes after 4), so no B code runs
without its budget. Nothing in F2 (vCPU 1's timer route removed) is
needed for it [I]; ten runs are too few to say.

## The probe [P]

No change to HAVEN or read-back. A probe branch in CI (as E0 in
`../20261124-lr-overflow/`): the two-vCPU qemu-psci build at HEAD, and
the same with F2, each read back 25 times on `cortex-a72` and 25 on
`max` (100 runs) with B1's P5 command (`--wait 20 --marker "IRQ test
done"` and the campaign's device). For every run, from read-back's report
and the HAVEN image it saves: the findings, and `hv_cpu_budget[c]`'s
`active` and `throttles` for CPUs 2 and 3 (found by symbol, decoded as
`scripts/qemu/partition-b-check.py` decodes them).

## Expectations

| Row | Check | Expected |
| - | - | - |
| W1 | how often "CPU c PPI 26 ... granted but disabled" appears, per build and model | reported with its 95 % interval [?: no rate predicted]; none in 100 runs leaves the reading untested, and says so |
| W2 | the reading's prediction | every run with the finding on CPU c has `hv_cpu_budget[c].active` = 0 in its snapshot; every run without it has `active` = 1 on CPUs 2 and 3. One run against this refutes the reading |
| W3 | baseline against F2 | the finding in both, or too rare to tell [?]; only in F2 would mean the reading misses something |
| W4 | CPU 2 | the same window exists; a finding on CPU 2 is possible and rarer than on CPU 3 [I] |

## After the probe [P]

If W2 holds, one of two fixes, chosen in a design of its own:

- **HAVEN:** a CPU reports ready after steps 3 and 4, so "ready" means
  enforced, which is what HAVEN's log line already claims; it changes the
  start handshake (B3, the timeout path) for A's and B's secondary CPUs.
- **Read-back:** the snapshot waits until every granted CPU's budget is
  active, with a time limit; a wait condition, not a new rule.

If W2 does not hold, the cause is open again and a new reading is
written down before anything else.

## Results (2026-12-01)

Probe at `1ea4ee5` (branch `probe/ppi26`: main at `4cd7039` plus the
probe script and workflow; HAVEN and read-back v19 unchanged).
`probe.py` and `probe-workflow.yml` here are that script and that
workflow. **[F]** fact from the runs or the code, **[I]** inference.
Each run's findings and budget values are in `runs-ci.jsonl` and
`runs-mac.jsonl`; nothing else from the runs is kept here.

- **CI** (the design): run 46471613109, four jobs in `debian:trixie`,
  QEMU 10.0.13 and Debian's cross GCC; 25 runs each. Kept 14 days: the
  jsonl and read-back's output, not the UART logs or images.
- **Mac** (not in the design, added because the one sighting was on the
  Mac): the same script and commit on an Apple M4 Pro, QEMU 11.1.3,
  Homebrew's `aarch64-linux-gnu-gcc` 15.2.0; `haven.elf` SHA-256 begins
  `7ce6c4c4` (b2) and `a3007ac1` (f2). UART logs kept in the workspace,
  not here.

Every run was read at the marker, none at the time limit [F]; read-back
polls for the marker, so "at the marker" means within one poll after it.

**When the snapshots came [F].** CPU 2's throttle count when the
snapshot was taken is a rough clock since B's budget start (one per
10 ms period, if B spends its whole budget each period [I]):

| Cell | CPU 2 throttles, Mac | CPU 2 throttles, CI | CI runs with 3 or fewer |
| - | - | - | - |
| b2, cortex-a72 | 2 to 3 | 20 to 24 | 0 of 25 |
| b2, max | 2 to 3 | 1 to 21 | 4 of 25 |
| f2, cortex-a72 | 2 to 3 | 1 to 22 | 16 of 25 |
| f2, max | 2 to 3 | 1 to 21 | 5 of 25 |

So most CI snapshots came about 200 ms after B's start, every Mac
snapshot within about 30 ms [I]. Only 25 CI runs are comparable with the
Mac's 100.

**The finding [F].**

| Cell | CI | Mac |
| - | - | - |
| b2, cortex-a72 | 0 of 25 (95 %: 0 % to 13.7 %) | 1 of 25, run 4 (0.1 % to 20.4 %) |
| b2, max | 0 of 25 (0 % to 13.7 %) | 0 of 25 (0 % to 13.7 %) |
| f2, cortex-a72 | 0 of 25 (0 % to 13.7 %) | 1 of 25, run 0 (0.1 % to 20.4 %) |
| f2, max | 0 of 25 (0 % to 13.7 %) | 1 of 25, run 23 (0.1 % to 20.4 %) |
| all | 0 of 100 (0 % to 3.6 %); 0 of the 25 comparable runs | 3 of 100 (0.6 % to 8.5 %) |

Each Mac finding is `("CPU 3 PPI 26", "missing interrupt binding",
"granted but disabled")`.

| Row | Result |
| - | - |
| W1 | **Reported** (above). The two set-ups may differ in rate, but 0 of 100 against 3 of 100 does not exclude chance (Fisher, two-sided, p about 0.25), and they differ in host, QEMU, compiler and, above all, in when the snapshot came. |
| W2 | **Holds where it could be tested.** On the Mac, in each of the three runs with the finding, `hv_cpu_budget[3]` had `active` = 0 and `throttles` = 0 while CPU 2's was active (3, 2 and 3 throttles), and the UART has "CPU 3 ready, partition B started": the snapshot fell after CPU 3's ready report and before its PPI 26 enable. In the other 97 Mac runs and all 100 CI runs both CPUs were active, so the second clause held 197 times; the first clause was never tested in CI [F]. No run went against it. |
| W3 | **Holds.** The finding came in the plain two-vCPU build (b2, 1 of 50 on the Mac) as well as with F2 (2 of 50); F2 is not needed [F]. |
| W4 | **Partly.** CPU 2 never had the finding in 200 runs (0 % to 1.8 %) against CPU 3's 3: seen less often, not shown to be rarer (Fisher p about 0.25). "Possible" is not shown. The code makes it expected to be much rarer: on CPU 2 the window would have to outlast CPU 3's whole start-up and A's path to the marker [I]. |

**Reading [I].** The finding is a snapshot taken while CPU 3 was between
its ready report and its budget start. In the three runs CPU 2 had its
usual 2 or 3 throttles, so CPU 3 spent tens of milliseconds on a few
register writes: the host scheduling QEMU's vCPU thread, not HAVEN's
code path. CPU 3 had not entered B: `hv_arch_start_partition` comes after
`hv_arch_budget_start` in `partition_b_secondary_cpu_init` [F]. That no B
code ran without its budget also needs `hv_arch_budget_start` to have
succeeded, and `partition.c` ignores its return value [F]. Its failure
conditions are static (the GIC set up, a redistributor for the CPU, budget
below period) and would fail every run, while CPU 3's budget was active
in the other 197 runs; so a failed start is ruled out by inference, and
with it, no isolation was lost. The ignored return value is a weakness of
its own (a CPU whose budget fails to start enters B unenforced) [F].

**Not tested:** partition A's secondary vCPUs. The probe's build has A on
one vCPU, and `partition.c`'s A secondary path has the same order (ready,
then PPIs and budget); it needs a Linux multi-vCPU build.

**Next [P], for the owner to choose** (the design's two fixes):

- **HAVEN:** a CPU reports ready after its PPIs and budget are set up, and
  a failed budget start parks the CPU instead of entering the partition.
  "CPU n ready" then means enforced. This changes the start handshake
  (B3) for A's secondary vCPUs and B's CPUs, and the path where the
  primary gives up: a CPU that set up its budget and is then told to park
  must stop its budget.
- **Read-back:** before the snapshot, wait until every granted, running
  CPU's `hv_cpu_budget[c].active` is 1, with a time limit, and report a
  CPU still inactive at the limit. CPUs waiting for the guest's CPU_ON
  (v12) are left out. It needs a live monitor, so the EL3 and dump paths
  can still catch the window; it reads `struct cpu_budget`, which then
  needs a size check like `ste_vmid`'s; and HAVEN's "ready" line stays
  early.

Recommended [I]: the HAVEN change, narrowed. The ignored budget-start
result is a real gap, a CPU entering a partition with no budget, and
reporting ready only after enforcement is set up fixes it and the window
together, for every observer, the board's EL3 path included. The
read-back wait would only hide the window from one method. This reverses
the first version of this record, which recommended read-back before
the review's point about the ignored return value.

## Independent review (2026-12-01)

A read-only agent that had not seen the work checked the first version of
the section above against the two jsonl files and the code. Every count,
run index, interval and throttle value matched, and `probe.py` decodes
`struct cpu_budget` as `budget_hw.c` lays it out. Its points, all applied
above:

1. "CPU 3 had not entered B" was tagged as fact; it also needs the budget
   start to have succeeded, and `partition.c` ignores that result: now
   argued as inference, and the ignored result named as a gap of its own
   (which changed the recommendation).
2. W4's "rarer" and W1's "depends on the host" were stronger than 0 and 3
   of 200 or 100 allow (Fisher p about 0.25): softened.
3. CI and Mac snapshots came at different times after B's start (CPU 2's
   throttles): the table above; only 25 CI runs compare with the Mac's.
4. The ready report was inferred: the three UART logs now cite it.
5. The window's length points to host scheduling; partition A's
   secondary vCPUs were not tested; the read-back fix's caveats (waiting
   CPUs, the EL3 path, the struct layout, HAVEN's early "ready"); W2's
   second clause did hold in CI; per-cell intervals; the Mac set-up
   (compiler, `haven.elf` hashes).

It could not check the CI run itself (only the jsonl) or anything from
the Mac beyond the jsonl.

