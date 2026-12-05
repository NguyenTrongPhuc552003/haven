# Each CPU's lifecycle state, kept by HAVEN and judged by read-back (design)

**Status:** design and expectations, 2026-12-05, before any code.
Owner: "It's up to u, it should be a long-term solution" (2026-12-05),
on v21's limit that a CPU stopped by request or by a panic is not judged
(`../20261203-readback-v21/`, review point 4).

## Why

Read-back decides whether a CPU runs a partition from one table,
`cpu_partition` (since v10), and since v21 judges the interrupts of a CPU
whose entry is 0 (rule P) [F]. That one number stands for several
different things, and some it cannot tell apart [F, from the code at
`main`]:

| What happened to the CPU | `cpu_partition` | What read-back concludes today |
| - | - | - |
| granted, never started | 0 | assignment drift; P judges it |
| setting up (between CPU_ON and entry) | 0 | assignment drift; P judges it ("not yet" read as "stale", v21 review point 9) |
| parked after a failed set-up or an ABORT (`secondary_park`) | 0 | assignment drift; P judges it |
| switched off by its guest (PSCI CPU_OFF, `hv_partition_vcpu_off`) | 0 | waiting, inferred from the vCPU table; not judged |
| stopped with its partition (SYSTEM_OFF or SYSTEM_RESET, another CPU's stop request, a stage-2 instruction abort) | unchanged | runs its partition: no finding |
| halted by `hv_panic` | unchanged (0 only if the panic came before the entry was set) | runs its partition: **no finding** |

The last row is a blind spot: HAVEN halting a CPU that was running a
partition leaves read-back's view unchanged, so read-back can report a
partition as served on a CPU that HAVEN has stopped [I, from the code;
row C5 measures it]. The fifth row is right only by accident: the entry
keeps its value because nothing clears it, not because "stopped" was
judged legitimate.

## Design [P]

**One state word per CPU, written only by that CPU at each transition,**
in `include/haven/cpu_state.h` with the values fixed there:

| Value | State | Set where |
| - | - | - |
| 0 | `OFF`: never started | (zero-initialised) |
| 1 | `SETUP`: between entry to HAVEN and the partition | each CPU's start (CPU 0 in `partitions_launch`; secondaries at their `*_secondary_cpu_init`) |
| 2 | `RUNNING` | just before entering the partition (`hv_arch_start_partition`); `hv_arch_set_cpu_partition` comes earlier, during set-up |
| 3 | `PARKED`: set-up failed or ABORT | `secondary_park` |
| 4 | `GUEST_OFF`: switched off by its guest | `hv_partition_vcpu_off` |
| 5 | `STOPPED`: its partition stopped (by the guest's SYSTEM_OFF or SYSTEM_RESET, another CPU's stop request, or a stage-2 abort) | the three parking loops in `el2_exceptions.c` and `take_requests` |
| 6 | `HALTED`: `hv_panic`, or an EL2 exception HAVEN cannot handle ("EL2 FATAL") | `hv_panic` and the fatal-exception loop, for the calling CPU |

`cpu_partition` keeps its meaning (the partition whose interrupts this
CPU takes) and its writers; the state word is beside it, exported as
`hv_cpu_state` (32-bit words, `_Static_assert`ed, as `cpu_partition`).

**Read-back v22** reads `hv_cpu_state` when the image has it (older
images: v21's behaviour, with an observation):

- **Rule H (halted):** a CPU the grant gives to a partition whose state
  is `HALTED`: `("CPU n", "CPU halted by HAVEN", ...)`.
- **Rule P** judges the CPUs whose state is `OFF`, `PARKED` or `HALTED`,
  instead of "entry 0 and not waiting". `SETUP` is not judged (set-up in
  progress, the v21 nit), nor `GUEST_OFF` or `STOPPED` (the partition, or
  HAVEN enforcing it, chose that).
- **Rule K (bookkeeping):** state and table must agree: `RUNNING` with
  entry 0, or a non-zero entry with state `OFF`, `PARKED` or `GUEST_OFF`
  (`SETUP` with an entry is normal: the entry is set during set-up): `("CPU n", "CPU state drift", ...)`. It checks HAVEN's two
  records against each other; read-back still judges the hardware
  separately.
- Assignment-drift findings name the CPU's state in their detail.
- The state values are read from `include/haven/cpu_state.h` by a unit
  test, so read-back and HAVEN cannot disagree on a number unnoticed.

Why this and not "clear `cpu_partition` on every stop": the table drives
interrupt routing (`irq.c`) and its 0 already means four different
things; one more would make the bookkeeping harder to judge, not easier
[I].

## Expectations

| Row | Check | Expected |
| - | - | - |
| C1 | unit tests | new read-back tests for each state (P judged or not, H, K both ways, an image without the state word) and for the header's values; every existing read-back and host test passes |
| C2 | the controls: scenario 1's six, scenario 2's three, `linux3`'s three, B1's b2 baseline (25 runs) | no finding from H, K or the new P; every granted, running CPU reads `RUNNING`; verdicts as before |
| C3 | the failed-setup probes F2, F3, F4 (CPU 3 parked), 25 each | findings as v21a (drift, PPIs 25 and 27 stale); CPU 3's state `PARKED` in all 75; no K finding |
| C4 | a probe build where partition B's guest is stopped by a stage-2 instruction abort on CPU 2 [?: whether a probe can trigger it reliably is part of the row] | CPU 2 `STOPPED`; no H, P or K finding for it |
| C5 | a probe build where CPU 2 calls `hv_panic` at the first exception it takes from partition B, read back with v21a and v22 on the same image | v21a: no finding names CPU 2 [P: the blind spot]; v22: "CPU 2 ... CPU halted by HAVEN", and P names CPU 2's enabled granted PPIs, in 25 of 25 |
| C6 | scenario 1's 99 cases (`v20-s1.json` as amended in #255), v21a against v22 | no verdict changes [I: the scenario-1 cases that halt do so before stage-2 setup, where M6 is already an error]; any change is listed with its cause |
| C7 | trusted code | +20 to +50 lines, all in state writes and the header |
| C8 | an independent review before the code merges | its points answered in this record |

C4 to C5 use probe builds, never merged, run on `cortex-a72` in CI. A row
that does not hold is recorded before anything changes.

## Limits known now

- `SYSTEM_RESET` still parks (a restart is not implemented); its state is
  `STOPPED` until it is.
- A CPU's state is written by that CPU: a CPU that hangs without reaching
  a transition keeps its last state. Read-back's other rules (registers,
  GIC) still see the hardware.
- The state word is HAVEN's own claim. Rule K checks it against HAVEN's
  other table, not against the hardware; M7 (EL3) can compare `HALTED` or
  `PARKED` with the CPU's registers later.

## Deviations from the design, recorded before the results

1. **The symbol is `hv_cpu_lifecycle`, not `hv_cpu_state`.** The first
   build failed to link: `arch/arm64/smp.c` already exports
   `hv_cpu_state[]`, the ready/GO/ABORT/FAILED handshake word that both
   the primary and the secondary write. The two words stay separate: the
   handshake has two writers and lives only for the start-up, the
   lifecycle state has one writer and lasts. Whether they should become
   one word is a question for the review.
2. **C4's probe uses the stop-request path**, not a stage-2 instruction
   abort: CPU 2's first physical interrupt carries a stop request
   (`take_requests`), which reaches `STOPPED` reliably; the stage-2 abort
   writer is checked by reading the code only.
