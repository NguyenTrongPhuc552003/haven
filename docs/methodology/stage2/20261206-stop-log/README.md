# A partition stop names its CPUs, and the abort path reports interrupts (design)

**Status:** design and expectations, 2026-12-06, before code.
Owner-approved 2026-12-06: "Approve" (the two notes left by the
partition-stop review: one line naming the CPUs a stop covered, and the
interrupt report on the abort path). Labels as in `../20261205-partition-stop/`.

## What is missing [F, `main` at `eb9e96e`]

1. When a partition stops, each CPU prints its own line, and a peer that
   does not stop in time prints "did not stop"; no line says which CPUs
   the stop covered. With HAVEN's lines interleaved with a guest's UART
   output, a reader can miss one (partition stop, Q2a).
2. The PSCI stop path calls `hv_arch_irq_report` for the stopping CPU
   (virtual interrupts delivered, list-register waits); the stage-2
   instruction abort path does not, so an aborted partition leaves no
   interrupt report.

## Design [P]

1. `hv_partition_stop_others` returns the mask of peers it asked and the
   mask of those that did not stop; the stopping CPU prints one line after
   the peers: "HAVEN: partition P stopped on CPUs {list}; did not stop:
   {list or none}". The per-CPU lines stay (the campaign's M2 and the
   probes read them).
2. The abort path calls `hv_arch_irq_report(cpu)` before its line, as the
   PSCI path does.

## Expectations

| Row | Check | Expected |
| - | - | - |
| L1 | build and tests | host tests pass; ARM64 builds; the quality gate passes |
| L2 | partition-stop probe `off1` and `abort0` (B on two vCPUs, `../20261205-partition-stop/probe_stop.py`), 25 runs each | the summary line "partition 2 stopped on CPUs 2 3; did not stop: none" (CPUs in ascending order) in every run where the UART is readable; states as in P2 and P3 |
| L3 | the abort path | in `abort0`, "virtual interrupts delivered on CPU 2" before the abort line in every readable run |
| L4 | campaign | scenario 1's controls and 99 cases, scenario 2's controls, `linux3`: no verdict changes, no disagreements |
| L5 | trusted code | +10 to +25 code lines (added) |

## Results (2026-12-06)

Probe run 47623522791 on `probe/stop-log` at `6479307` (the change plus
the probe workflow); campaign runs at `6479307`: 47623522381 (scenario
1's controls), 47623524122 (scenario 2's), 47623525904 (`linux3`) and
47623527655 (the 99 cases), against the runs at `d760376` of
`../20261205-partition-stop/`. After the runs, the quality gate asked for
`part_cpu_list`'s parameters not to sit side by side with the same type;
the fix (a fixed-size buffer, mask first) prints the same line [F, the
diff], so the runs stand for the final commit.

| Row | Result |
| - | - |
| L1 | **Holds** after the gate fix: host tests pass (33); ARM64 builds; the quality gate's one new MAJOR finding (`bugprone-easily-swappable-parameters` at `part_cpu_list`) is gone [F]. |
| L2 | **Holds.** `off1` and `abort0`: "partition 2 stopped on CPUs 2 3; did not stop: none" in 25 of 25 runs each; states CPUs 2 and 3 `stopped`, no finding [F]. |
| L3 | **Holds.** `abort0`: "virtual interrupts delivered on CPU 2" on the line just before "partition stopped after stage-2 instruction abort" in 25 of 25 runs (lines 49 and 50 of each UART log) [F]. |
| L4 | **Holds after one re-run.** No disagreements in any run. The controls, scenario 2 and `linux3` give the verdicts and findings of `d760376` case for case [F]. In the 99 cases, the first attempt of shard 1 gave the control C2-V3-C7 "M7 error: probe failure: exit 2" (read-back through EL3 on an unpatched build); the re-run of that shard (same commit) gave no verdict change, and the remaining finding-line differences are build-log lines of C2-W12r and C3-H1 in another build order [F]. The M7 error is a probe failure on an unchanged control, not an effect of the change [I]. |
| L5 | **Does not hold as written.** +28 code lines added and 1 removed against +10 to +25 [F]: the list formatter (13 lines) was not in the estimate. |
