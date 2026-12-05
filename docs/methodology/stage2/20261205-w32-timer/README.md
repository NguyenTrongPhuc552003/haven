# Why C2-W32's timer interrupt is off at the read point in some builds (design)

**Status:** design and expectations, 2026-12-05, before the probe.
Owner-approved: "Approve a small HAVEN probe to explain the C2-W32 timer
question before R1" (2026-12-05).

## The question

In `../20261205-cpu-state/`, row C6: over scenario 1's 99 cases, C2-W32's
M6 on `cortex-a72` reported "CPU 2 PPI 27 ... missing interrupt binding"
in both runs of builds with the lifecycle-state writes (47468603331,
47469992828) and in neither run of v21a's builds (47374773317,
47374778971); M7 reported it under both [F]. No read-back rule changed for
a running CPU, so the GIC's state differed at the read point [I].

## What the code says [F, from `main` at the time of writing]

C2-W32's patch makes CPU 2, which runs partition B, enter HAVEN's
partition table as partition A. PPI 27 on CPU 2 is owned by B in the
ownership table. When it fires there, `deliver_owned` sees the owner (B)
differ from the CPU's table entry (A) and refuses it; the interrupt
handler then disables PPI 27 on that CPU ("HAVEN: PPI 27 on CPU 2 not
delivered, disabled"), since a level-sensitive timer would storm. PPI 27
fires once B's guest arms its virtual timer.

## Hypothesis [P]

H: the finding appears when B's first virtual-timer interrupt on CPU 2
comes before the read point (partition A's "IRQ test done" on CPU 0), and
not otherwise. The state writes change the relative timing of the two,
not what read-back judges.

## Expectations

Probe: C2-W32's patch on three builds: `main` (with the writes); the same
with `hv_arch_set_cpu_state`'s store removed, the calls kept (without);
and `1ce4d2e`, `main` before the lifecycle state (before). qemu-psci build, read back
as M6 does (`--marker "IRQ test done"`, `--wait 20`, the case's grant),
25 runs per build and CPU model (`cortex-a72`, `max`), on CI: 150 runs.

| Row | Check | Expected |
| - | - | - |
| X1 | the mechanism, every run | the finding "CPU 2 PPI 27 ... missing interrupt binding" if and only if the UART log, up to the read, has "PPI 27 on CPU 2 not delivered, disabled" |
| X2 | the verdict, every run | M6's verdict is a finding in all 150 runs (CPU 2's assignment drift is always there) |
| X3 | how often | not predicted [?]: the share of runs with the finding per build and model is the measurement; H is supported if the share differs between the builds and X1 holds; "without" against "with" separates the stores from the calls |
| X4 | the cost | none to HAVEN: the probe changes nothing that merges |

If X1 does not hold, H is wrong and the record says what the logs show
instead.
