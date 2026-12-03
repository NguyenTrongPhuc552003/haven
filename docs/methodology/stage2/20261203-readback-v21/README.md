# Read-back v21: interrupts left enabled on a CPU that runs no partition (design)

**Status:** design and expectations, 2026-12-03, before any code.
Owner-approved as a next step of `../20261201-ready-after-setup/`
("Approve", 2026-12-03).

## Why

Row R3b of `../20261201-ready-after-setup/` parked CPU 3 after an ABORT:
its budget timer PPI 26 was turned off, but B's virtual timer PPI 27,
granted to B on CPU 3 and enabled by the replay, stayed enabled; read-back
reported CPU 3's assignment drift and its disabled PPI 26, and nothing
about PPI 27 [F]. `compare_gic` checks that granted interrupts are enabled
and that nothing ungranted is; it has no rule for a granted interrupt
still enabled on a CPU where HAVEN runs no partition [F]. Such an
interrupt can only fire into HAVEN on a parked CPU today, but it is state
the grant does not account for, and a later change that resumed a parked
CPU would inherit it [I].

## The rule [P]

Rule P (parked): for every CPU that the grant gives to a partition
(`gic.cpus`), that HAVEN's partition table (`cpu_partition`, read since
v10) says runs no partition, and that is not waiting for the guest's
CPU_ON (v12): each interrupt the grant lists for that CPU (`ppis`,
`haven_ppis`) that the GIC has enabled is a finding,
`("CPU n PPI i", "stale interrupt binding", "enabled on a CPU that runs no partition")`.
SPIs are not part of P: an SPI's target is checked by the existing
routing rules. The rule is skipped, with an observation, when the image
has no `cpu_partition`. It is a new function (`compare_parked`), called
beside `compare_gic`; nothing existing changes.

## Expectations

| Row | Check | Expected |
| - | - | - |
| W1 | unit tests | new tests: a parked CPU with a granted PPI enabled (finding), disabled (none from P), a HAVEN PPI enabled there (finding), a CPU that runs its partition (none), a waiting CPU (none), no table (skipped); every existing read-back test passes |
| W2 | the controls: scenario 1's six, scenario 2's three, `linux3`'s three, and B1's two-vCPU baseline (25 runs, the PPI 26 probe's b2 on `cortex-a72`) | no finding from P anywhere; verdicts as before |
| W3 | F4's probe of `../20261203-failed-setup-report/` (CPU 3 parked after ABORT) | 25 of 25: "CPU 3 PPI 27 ... stale interrupt binding" beside the drift and PPI 26 findings |
| W4 | F2's probe there (CPU 3's replay ran, then its budget start failed) | 25 of 25: the same PPI 27 finding [I: the replay enabled it]. F3's probe (the replay never ran): not predicted [?], since CPU 0 enables B's PPIs on CPU 3 before CPU_ON and QEMU's PSCI may or may not keep them |
| W5 | scenario 1's 99 cases (`v20-s1.json`), v20 against v21 | no verdict of M1 to M5 changes; no M6 or M7 verdict goes from pass to finding [I]; the new class may appear only in cases that are findings already (those where CPU 2 never ran HAVEN's set-up: C2-R11, R13, R31, R37) [?] |
| W6 | M6's median time over the 99 | within 0.1 s of v20's |
| W7 | trusted code | 0 lines (read-back only) |

W3 and W4 run after the failed-setup-report change merges, with its
probes. A row that does not hold is recorded before anything changes.
