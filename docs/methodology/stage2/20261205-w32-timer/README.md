# Why C2-W32's timer interrupt is off at the read point in some builds (design)

**Status:** design and expectations, 2026-12-05, before the probe;
results added the same day (below).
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

## Deviation found after the run

The "without" build cannot test X1. Read-back v22 reads
`hv_cpu_lifecycle[]`, the stores this build removes, so every CPU reads as
`off`: v22 then reports "CPU state drift" on CPUs 0 and 2, judges CPU 2's
enabled PPIs 25 and 26 as stale and expects no PPI 27 there [F, the
findings below]. The design missed that the variant takes away an input of
the read-back it is judged by. Its UART lines are still a measurement of
the mechanism (X3); its findings are not one of X1.

## Results (2026-12-05)

Run 47475483795 on branch `probe/w32-timer` at `a5fc8f0` (`main` with this
record's design, plus the probe; each job logs the commit it built: `with`
and `without` built `a5fc8f0`, `before` built `1ce4d2e`). The UART line
counts as "up to the read": read-back stops QEMU after it sees the marker
and reads the GIC after the stop, so anything in `uart.log` came first
[F, `readback.py`].

| Build | CPU model | "not delivered, disabled" line | "CPU 2 PPI 27 ... missing" |
| - | - | - | - |
| with | `cortex-a72` | 25 of 25 | 25 of 25 |
| with | `max` | 0 of 25 | 0 of 25 |
| without | `cortex-a72` | 25 of 25 | 0 of 25 (deviation above) |
| without | `max` | 25 of 25 | 0 of 25 (deviation above) |
| before | `cortex-a72` | 12 of 25 | 12 of 25 |
| before | `max` | 25 of 25 | 25 of 25 |

| Row | Result |
| - | - |
| X1 | **Holds where it can be judged.** In the 100 runs of `with` and `before`, the finding came in exactly the runs whose UART had the line, run for run [F]. In `without`, the line came in all 50 runs and the finding in none, for the reason in the deviation above [F]. |
| X2 | **Holds.** "CPU 2: CPU assignment drift" in all 150 runs, so M6's verdict is a finding in every run [F]. |
| X3 | **Measured; H supported.** The share moves with the build and the CPU model in both directions: `with` 25 of 25 on `cortex-a72` and 0 of 25 on `max`, `before` 12 and 25 [F]. A build that differs from `with` only by a missing store turns `max` from 0 to 25 of 25 [F]. And one build on one model (`before`, `cortex-a72`) gives both outcomes, 12 to 13 [F]. So the finding depends on when B's first virtual-timer interrupt on CPU 2 lands against partition A's marker, which any code change and the CPU model shift; it is a race under QEMU's TCG timing, not an effect of the state writes on HAVEN's behaviour [I]. |
| X4 | **Holds.** No change outside this record; the probe branch is not merged [F]. |

### What this changes

- `../20261205-cpu-state/` C6's inference "it follows the HAVEN build,
  not chance" was half right: it follows the build and the CPU model, and
  within one build it can also follow chance (`before` on `cortex-a72`).
  The v21a builds' 0 of 2 fits a share like `before`'s 12 of 25 [I]. A
  note there points here.
- Both footprints of C2-W32 are correct reports of the same injected
  fault: HAVEN's table says A where B runs, and when B's timer fires
  before the read HAVEN refuses and disables it, which read-back sees
  [I, from the code above and X1]. M6's verdict does not depend on which
  footprint a run shows (X2), and the campaign scores verdicts, so no case
  expectation changes.
- When finding lists are compared between builds, a "CPU 2 PPI 27 ...
  missing interrupt binding" that comes or goes in C2-W32 is timing, not a
  regression. The same can hold for any case whose findings include an
  interrupt that fires only once a guest arms it [I].

The probe (`probe_w32.py`) and its workflow (`probe-workflow.yml`) are kept
here as run at `a5fc8f0`; on the probe branch the workflow sits at
`.github/workflows/probe-w32.yml`.
