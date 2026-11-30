# PPI 26 seen disabled on one of B's CPUs (design)

**Status:** design and expectations, 2026-12-01, before any probe or
code. Owner-approved ("Approve", 2026-11-30).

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
