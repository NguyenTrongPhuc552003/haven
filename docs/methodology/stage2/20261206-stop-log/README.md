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
