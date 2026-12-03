# A CPU reports ready only after its budget runs (design)

**Status:** design and expectations, 2026-12-01, before any code.
Owner-approved: the HAVEN fix recommended by `../20261201-b-ppi26-window/`
("Approve to all of your next suggested actions", 2026-12-01).

## Why

The PPI 26 probe (`../20261201-b-ppi26-window/`) found read-back's
snapshot taking B's CPU 3 after it reported ready and before its budget
started. Its review found the larger point: every call of
`hv_arch_budget_start` ignores or only logs the result, so a CPU whose
budget fails to start runs its partition with no budget [F].

## What the code does today [F]

`src/core/partition.c` at `4741009`:

| Site | Order | Result of `hv_arch_budget_start` |
| - | - | - |
| B's CPUs, `partition_b_secondary_cpu_init` | EL2 set-up, stage 2, VMPIDR, **ready**, PPI replay (`hv_irq_cpu_online`), budget, enter B | `(void)` |
| A's secondary vCPUs, `partition_a_secondary_cpu_init` | EL2 set-up, stage 2, VMPIDR, **ready**, PPI replay, budget, enter A | `(void)` |
| CPU 0, `partitions_launch` | budget, then enter A | logged on success only; A is entered either way |

The handshake (`arch/arm64/smp.c`): the secondary sets READY and waits;
the primary, waiting up to 100 ms (`PART_B_READY_US`,
`PART_A_READY_US`), answers GO, or ABORT once the time is up, and goes
on. So from GO to the end of the budget start the secondary is still
setting up while HAVEN has logged "CPU n ready, partition B started".
`hv_arch_budget_start` fails only on static conditions (CPU index,
budget at or above the period, the GIC refusing PPI 26), so a failure
would come every boot, not now and then [F, from `arch/arm64/budget_hw.c`].

## Change [P]

1. **Ready after set-up.** On A's and B's secondary CPUs, the PPI replay
   and the budget start move before the ready report. "Ready" then means
   the CPU's interrupts and budget are in force; HAVEN's log line becomes
   true when printed, and any snapshot after it sees them.
2. **A failed budget start stops the CPU.** A secondary whose budget does
   not start does not report ready: it parks, the primary times out and
   logs "not ready", and the partition does not run there. On CPU 0 a
   failed start is `hv_panic("partition A budget start failed")`: the
   system does not start unenforced.
3. **ABORT after set-up.** A secondary told ABORT (the primary gave up)
   has now started its budget, so it stops it before parking: a new
   `hv_arch_budget_stop(cpu)` (EL2 timer off, PPI 26 disabled, `active`
   0).

Nothing changes in read-back. The 100 ms deadlines stay; the set-up they
now cover is a few register writes plus the redistributor replay.

## Expectations

| Row | Check | Expected |
| - | - | - |
| R1 | the checks that exist: host tests, qemu-direct, partition B (one and two vCPUs, QEMU's PSCI and TF-A), Linux in A on 2 and 3 vCPUs, the campaign's controls in scenarios 1 and 2 and `linux3` | all pass as before |
| R2 | the window, seeded: a probe build delays B's CPU 3 by 2 s between the old ready point and its PPI replay (the code at `main`) | read-back with `grant-b2.json` reports "CPU 3 PPI 26 ... granted but disabled" in at least 23 of 25 runs |
| R3 | the same 2 s delay after the change (now before the ready report) | the primary logs "CPU 3 not ready within 100 ms"; CPU 3 never logs as started; read-back reports CPU 3 as not running partition B (assignment or stage-2 drift); no run has HAVEN log CPU 3 as started while its budget is inactive |
| R4 | after the change, a 50 ms delay at the same place (within the deadline) | the primary waits, logs "CPU 3 ready"; in 25 of 25 runs both B CPUs have `active` = 1 in the snapshot and no PPI 26 finding |
| R5 | a seeded budget failure (probe build: `hv_arch_budget_start` returns 0 for CPU 3) | CPU 3 not started, logged; partition B runs on CPU 2 only; read-back reports CPU 3 as not running B |
| R6 | a seeded budget failure on CPU 0 (probe build: budget equal to the period) | HAVEN stops with "partition A budget start failed" before entering A |
| R7 | the PPI 26 probe again (`../20261201-b-ppi26-window/probe.py`, 100 runs, CI) | no PPI 26 finding, and both B CPUs active in every snapshot |
| R8 | trusted code | +15 to +40 lines |

R2 to R6 use probe builds (a delay or a forced failure in a scratch
copy), never merged; R2 to R5 run 25 times each on `cortex-a72` in CI.
A row that does not hold is recorded before anything changes.

### Added on 2026-12-03, after R3's first runs and before its own

R3's runs (below) read B's memory while CPU 3 was still inside the 2 s
delay, so they never reached the path where a late CPU is told ABORT. One
row reads back after that path instead:

| Row | Check | Expected |
| - | - | - |
| R3b | the 2 s delay of R3, read back only once CPU 3 has parked (probe build: `secondary_park` prints "PROBE: CPU 3 parked" after clearing its partition; that line is the read-back marker) | in 25 of 25 runs on `cortex-a72`: the marker comes after "CPU 3 not ready within 100 ms"; CPU 3's `active` is 0; read-back reports CPU 3's assignment drift (granted to B, HAVEN runs none) and "CPU 3 PPI 26 ... granted but disabled"; no run logs CPU 3 as started. Whether read-back also reports PPI 27, which the parked CPU leaves enabled, is not predicted [?] |

## Results (2026-12-03)

Code under test: `8b14fb4` (branch `feat/ready-after-setup`, PR #245);
"before" is `origin/main` at `5273b95`. Probe builds come from branch
`probe/ready-after-setup` (not for merge): runs 47117297590 (`053c7f1`)
and 47118168356 (`34ea7e9`, the same probes printing each run's finding
classes), and 47119024914 (`ef7c851`, R3b). All on GitHub's `ubuntu-24.04`
in `debian:trixie` (Debian's QEMU and `gcc-aarch64-linux-gnu`),
`cortex-a72` unless said. The per-run lines below are read from the job
logs; each job also kept its `runs.jsonl` as an artifact.

| Row | Result |
| - | - |
| R1 | **Holds.** PR #245's CI passes at `8b14fb4` (host tests, qemu-direct, partition B one and two vCPUs under QEMU's PSCI and TF-A, Linux in A on 2 and 3 vCPUs). Campaign controls at `8b14fb4`: scenario 1's six (`lr-controls-boot.json`, run 47118859379) and scenario 2's three (`lr-controls-linux2.json`, run 47118864083) pass every method, 0 disagreements with the expectations; `linux3` (`n3.json`, run 47118868881): the three controls pass every method; its one disagreement, N3-W1 M1 (expected pass, got finding), is the stale expectation in `n3.json` that v19 and v20 also showed [F]. |
| R2 | **Holds.** "CPU 3 PPI 26 ... missing interrupt binding" in 25 of 25 runs (first run) and 24 of 25 (second), the only finding where the second run printed them. HAVEN logged "CPU 3 ready, partition B started" in all 50; CPU 3's budget was inactive at the snapshot in the 49 runs with the finding and active in the one without [F]. |
| R3 | **Holds in three clauses of four.** In 50 of 50 runs the primary logged "CPU 3 not ready within 100 ms - partition B not started", CPU 3 never logged as started, and no run had HAVEN log CPU 3 as started with its budget inactive. The third clause does not hold as written: in the 25 runs that printed their findings, read-back reported "CPU 3 PPI 26 ... missing interrupt binding" only, not CPU 3's assignment drift [F]. CPU 3's partition was still B in HAVEN's table and its budget inactive, which places the snapshot inside the 2 s delay, before CPU 3 reached the ABORT path [I]. R3b was added for that path before its run (above). |
| R3b | **Holds.** 25 of 25: "PROBE: CPU 3 parked" after "CPU 3 not ready within 100 ms"; CPU 3's `active` 0; read-back reports exactly CPU 3's assignment drift and "CPU 3 PPI 26 ... missing interrupt binding"; CPU 3 never logged as started [F]. The open question: read-back did **not** report PPI 27, which the parked CPU leaves enabled [F]. Read-back checks that granted interrupts are enabled; it has no rule for an interrupt left enabled on a CPU that no longer runs the partition it is granted to [I]. |
| R4 | **Holds.** 50 of 50 (two runs of 25): "CPU 3 ready, partition B started", both B CPUs `active` = 1, no finding, exit 0 [F]. |
| R5 | **Holds.** 50 of 50: "CPU 3 not ready within 100 ms - partition B not started"; B runs on CPU 2 only (CPU 2 ready and started, `active` 1; CPU 3's 0); read-back reports CPU 3's PPI 26 in all 50 and, in the 25 that printed every finding, CPU 3's assignment drift with it and nothing else [F]. |
| R6 | **Holds.** 10 of 10 (two runs of 5): "partition A budget start failed"; read-back reports "CPU 0 PPI 26 ... missing interrupt binding", and in the 5 runs that printed every finding nothing else [F]. One thing the design did not say: B had started on CPUs 2 and 3 before CPU 0's check, and their budgets stayed active (`active` 1 on both) after HAVEN stopped on CPU 0 [F]. `hv_panic` stops CPU 0 only: B keeps running, enforced, while A never starts [I]. |
| R7 | **Holds.** 200 runs (two runs of the 100: b2 and F2, `cortex-a72` and `max`, 25 each): no PPI 26 finding, both B CPUs `active` = 1 in every snapshot [F]. Every b2 run exits 0 with no finding; every F2 run exits 1, and the 50 that printed their findings report "CPU 3 PPI 27 ... missing interrupt binding" and nothing else: F2's own seeded removal of vCPU 1's timer route (`../20261128-partition-b-vcpus/`) [F]. |
| R8 | **Holds.** `src/` and `arch/`: +39 and -20 lines that are neither blank nor comment-only, +19 net; `tools/scripts/tcb-loc.sh` gives +33 (12087 to 12120), counting comments [F]. The script reads its directory argument only as its second argument (`$2`), so `tcb-loc.sh DIR` measures the checkout it sits in; the counts here used `tcb-loc.sh --verbose DIR` [F]. |

### What this changes

- HAVEN's "CPU n ready, partition B started" is now true when printed:
  B's and A's secondary CPUs report ready only with their interrupts
  replayed and budget running (R2 against R4, R7) [F].
- A budget that does not start no longer leaves a CPU running
  unenforced: a secondary parks and is reported (R5), CPU 0 stops (R6)
  [F].
- Two things are left as they are, and recorded: a parked CPU keeps PPI
  27 enabled, which read-back does not see (R3b); and a stop on CPU 0
  leaves B running on its own CPUs (R6). Neither lets a partition run
  without its budget [I].
