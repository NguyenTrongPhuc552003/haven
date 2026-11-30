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

Probe at `1ea4ee5` (branch `probe/ppi26`, main at `4cd7039` plus
`probe.py` and the probe workflow; HAVEN and read-back v19 unchanged).
`probe.py` and `probe-workflow.yml` here are that script and that workflow. **[F]** fact from the runs, **[I]**
inference. Each run's findings and budget values are in `runs-ci.jsonl`
and `runs-mac.jsonl`.

- **CI** (the design): run 46471613109, four jobs in `debian:trixie`,
  QEMU 10.0.13, 25 runs each.
- **Mac** (not in the design, added because the one sighting was on the
  Mac): the same script and commit, QEMU 11.1.3, 25 runs per cell.

Every run was read at the marker, none at the time limit [F].

| Cell | CI: runs with the finding | Mac: runs with the finding |
| - | - | - |
| b2, cortex-a72 | 0 of 25 | 1 of 25 (run 4) |
| b2, max | 0 of 25 | 0 of 25 |
| f2, cortex-a72 | 0 of 25 | 1 of 25 (run 0) |
| f2, max | 0 of 25 | 1 of 25 (run 23) |
| all | **0 of 100** (95 %: 0 % to 3.6 %) | **3 of 100** (95 %: 0.6 % to 8.5 %) |

| Row | Result |
| - | - |
| W1 | **Holds** (a report row). In CI 0 of 100; on the Mac 3 of 100, each `("CPU 3 PPI 26", "missing interrupt binding", "granted but disabled")` [F]. The rate depends on the host or the QEMU version [I]; this probe cannot tell which. |
| W2 | **Holds where it could be tested.** On the Mac, in each of the three runs with the finding, `hv_cpu_budget[3]` had `active` = 0 and `throttles` = 0 in the snapshot, while CPU 2's was active (2 or 3 throttles); in the 97 runs without it, both CPUs were active [F]. In CI no run had the finding, and all 100 had both CPUs active: consistent, but no test of the prediction [F]. No run went against it. |
| W3 | **Holds.** The finding came in the plain two-vCPU build (b2, 1 of 50 on the Mac) as well as with F2 (2 of 50); F2 is not needed [F]. |
| W4 | **Partly.** CPU 2 never had the finding in 200 runs (95 %: 0 % to 1.8 %), so "rarer than on CPU 3" holds; "possible" is not shown [F]. |

**Reading.** The finding is a snapshot taken while CPU 3 was still
between its ready report and its budget start [I, supported by W2]. CPU
3 had not entered partition B then: `hv_arch_start_partition` comes after
`hv_arch_budget_start` [F]. So no B code ran without its budget; read-back
reported a state HAVEN was still building, a false finding for isolation
[I].

**Next [P], for the owner to choose** (the design's two fixes):

- **HAVEN:** a CPU reports ready after its PPIs and budget are set up, so
  "CPU n ready, partition B started" means enforced. This touches the
  start handshake (B3) for A's secondary vCPUs and B's CPUs, and the
  path where the primary gives up: a CPU that set up its budget and is
  then told to park must also stop its budget.
- **Read-back:** before the snapshot, wait until every granted CPU's
  `hv_cpu_budget[c].active` is 1, with a time limit, and report a CPU
  still inactive at the limit. No change to HAVEN.

Recommended: read-back [I]. The window does not weaken isolation, so
changing HAVEN's trusted start path is not justified by this
observation; and read-back's snapshot should describe enforcement that
has been set up, which is a question for read-back's trigger.
