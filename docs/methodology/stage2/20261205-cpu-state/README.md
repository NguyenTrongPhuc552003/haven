# Each CPU's lifecycle state, kept by HAVEN and judged by read-back (design)

**Status:** design and expectations 2026-12-05, before any code (#256);
results, the independent review and v22a 2026-12-05, below.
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
   `hv_cpu_state[]`, the start-up handshake word (ENTERED, READY, FAILED,
   OFF; written by the secondary itself, in `boot.S` and `smp.c`, while
   the primary answers in `hv_cpu_go[]`; `hv_arch_cpu_prepare_start`
   reads it to refuse a restart). The first version of this deviation said
   both CPUs write it; the review corrected that (point 4 below).
2. **C4's probe uses the stop-request path**, not a stage-2 instruction
   abort: CPU 2's first physical interrupt carries a stop request
   (`take_requests`), which reaches `STOPPED` reliably; the stage-2 abort
   writer is checked by reading the code only.
3. **CPU 0's SETUP is written in `haven_init`**, at the first point that
   knows the CPU number, not in `partitions_launch` as the design said: an
   earlier write covers more of CPU 0's set-up.
4. **C5's probe panics at CPU 2's first budget expiry**, not at "the first
   exception it takes from partition B": the expiry interrupt comes from
   partition B's time on CPU 2 and is deterministic.

## Independent review (2026-12-05)

A read-only agent that had not seen the work reviewed the code, the record
and the probe logs; its recount agrees with the probe results below. No
blocker in the code. Its points, and what is done:

| # | Point | Done |
| - | - | - |
| 1 | C2 and C6 cannot be written until their campaign runs finish | the results wait for them |
| 2 | stop2 run 17 read back while CPU 0 was still setting up: "CPU 0: CPU assignment drift" and "CPU 0 PPI 26: missing interrupt binding" | reported under C4. The older rules stay as they are for a CPU in SETUP: a CPU still setting up at the read point is not serving its grant then, and silencing them would hide a CPU that hangs in set-up [I]. The drift now names the state |
| 3 | C5: two v21a runs triggered on the time limit (interleaved UART); the probe's panic point differs from the design | counts split by trigger in C5; deviation 4 |
| 4 | deviation 1's reasoning was wrong; consider folding the handshake values into the lifecycle word; `HV_CPU_OFF` and `HV_CPU_STATE_OFF` are both 0 with different meanings | deviation 1 rewritten. Kept as two words, decided: the handshake is a protocol between two CPUs with its own readers (`prepare_start`, the primary's wait), the lifecycle word an observation for read-back; folding them would put read-back's needs into the start-up protocol. The distinct prefixes stay; the header says which is which |
| 5 | the EL2 FATAL path writes HALTED after its UART output, so a fault there loses it | v22a: written first, as in `hv_panic` |
| 6 | the drift-detail rewrite is inline in `main()` and untested; `STATE_*` and `CPU_STATE` are not tied; an image without the word is untested | v22a: `compare_cpus` takes the states and names them; the constants come from one table; tests for both and for a missing symbol |
| 7 | OFF also covers a CPU parked in `boot.S` (not at EL2) and one between firmware CPU_ON and C entry; GUEST_OFF stays until a restarted vCPU writes SETUP; PARKED at a refused CPU_OFF differs from a failed set-up | recorded as limits below |
| 8 | `hv_partition_vcpu_off` clears the table before writing GUEST_OFF, so a snapshot between them makes K fire; P's waiting exemption comment is narrower than the code | v22a: GUEST_OFF first; the comment says what the code does |
| 9 | a halted CPU that is not granted gives no finding at all | v22a: an observation line |
| 10 | on hardware, a debugger's memory port may not see dirty cache lines: release stores suffice in QEMU only | recorded as a limit for G3 (the board), with `cpu_partition` |
| 11 | rework to expect: SYSTEM_RESET restart (the `.bss` clear zeroes other CPUs' words), CPU hotplug (a path from STOPPED or PARKED back to OFF) | recorded as limits |
| 12 | covered and correct: every entry, park and stop path, `take_requests` (STOPPED before `cpu_stopped`), `hv_panic`, SError via `hv_fatal_exception`, nothing before `.bss`, the boot profiles, the header test, C3 | none |
| 13 | C7's counting method; CPU 0's SETUP in `haven_init` unrecorded; C4's stage-2 abort path only read | C7 states the method; deviation 3; C4 as recorded |

### v22a: expectations, before its code

| Row | Check | Expected |
| - | - | - |
| D1 | unit tests | new tests pass: drift detail names the state (through `compare_cpus`), constants from one table, an image without `hv_cpu_lifecycle` (None, no finding), a halted CPU that is not granted (observation, no finding); every read-back and host test passes |
| D2 | the probes of C2 to C5 again at v22a, 25 each | as C2 to C5 at `22afbfc`, case for case: b2 clean and running; F2, F3, F4 PARKED with drift, PPI 25 and PPI 27 stale; stop2 STOPPED with no finding for CPU 2; halt2 H and P for CPU 2, v21a nothing |
| D3 | the controls (scenario 1's six, scenario 2's three, `linux3`) and the 99 cases at v22a | the verdicts of the runs at `22afbfc`, case for case; 0 disagreements against the amended `v20-s1.json` (#255) except where those runs differ from the v21a baseline, which is named |
| D4 | trusted code over `22afbfc` | +5 to +15 lines (the reorderings and the observation's path are in read-back) |

## Limits known now (after the review)

- OFF also describes a CPU that `boot.S` parks because it is not at EL2,
  and one between the firmware's CPU_ON and its C entry.
- After CPU_ON restarts a vCPU switched off by its guest, the word reads
  GUEST_OFF until the CPU writes SETUP (the first statement of its set-up).
- PARKED covers a failed set-up, an ABORT, and a firmware that refused
  the guest's CPU_OFF.
- On the board, a debugger may read stale words unless the terminal
  transitions clean their cache line (`dc civac`); QEMU reads memory
  directly. The same holds for `cpu_partition` (G3).
- A SYSTEM_RESET restart, when it exists, must not clear the other CPUs'
  words; CPU hotplug needs a path from STOPPED or PARKED back to OFF.

## Results (2026-12-05)

Code at `22afbfc` (v22) and `6cf7c93` (v22a), branch `feat/cpu-state`,
PR #257. Probes on `probe/cpu-state` (the branch plus `probe_state.py`
and its workflow; each job logs the commit it built): run 47468576726 at
`97ad2ba` (v22) and 47469987788 at `f4f7611` (v22a), 25 runs per
variant on `cortex-a72`; the v21a read-back for C5 is `main`'s
`tools/readback` at `1ce4d2e`, run on the same build. Campaign runs at
`22afbfc`: 47468595979 (scenario 1's six controls), 47468598408
(scenario 2's three), 47468601066 (`linux3`), 47468603331 (the 99 cases);
at `6cf7c93`: 47469986718, 47469988582, 47469990627, 47469992828. The v21a
baselines: 47374756083, 47374762613, 47374768044, 47374773317. Per-case
findings are read from the job logs; the per-run states from the probes'
lines.

| Row | Result |
| - | - |
| C1 | **Holds.** 14 new tests in `test_v22.py` at v22, 19 with v22a's; the read-back suite passes (12 skipped without `dtc`); the 33 host tests pass; the header test reads the values from `cpu_state.h` [F]. |
| C2 | **Holds.** The nine controls and `linux3`'s three: no finding, the same verdicts as the v21a baselines case for case, 0 disagreements, at both commits [F]. B1's b2 baseline: 25 of 25 at each commit, exit 0, no finding, states CPU 0 running, CPU 1 off (not granted), CPUs 2 and 3 running [F]. The campaign logs carry verdicts and findings, not the states, so "every running CPU reads RUNNING" is observed in the b2 runs only [F]. |
| C3 | **Holds.** F2, F3 and F4, 25 of 25 each at both commits: CPU 3 `parked`; exactly CPU 3's assignment drift and "CPU 3 PPI 25" and "CPU 3 PPI 27 ... stale interrupt binding"; no K finding [F]. ("As v21a" compares with v21a's record, not the same build.) |
| C4 | **Holds for CPU 2 in 25 of 25, with one run to report.** stop2 (the stop-request path, deviation 2): CPU 2 `stopped` and no H, P or K finding for it in every run, at both commits [F]. In one run at each commit the marker line came before the other CPUs had finished setting up, and the read showed CPU 0 (and at `6cf7c93` CPU 3) in `setup` with their assignment drift and "PPI 26 ... missing interrupt binding": the older rules report a CPU still setting up, as decided in review point 2 [F]. One run at each commit missed its marker (interleaved UART) and read at the time limit, with the same states and no finding [F]. The stage-2 abort writer was read, not run. |
| C5 | **Holds.** halt2, 25 of 25 at each commit: CPU 2 `halted`; v22 reports "CPU 2: CPU halted by HAVEN" and "CPU 2 PPI 25", "PPI 26" and "PPI 27 ... stale interrupt binding"; v21a on the same build reports nothing (exit 0) [F]. At `22afbfc` the v21a reads triggered on the marker in 23 runs and on the time limit in 2; at `6cf7c93` in 24 and 1. The blind spot the design named is observed: without the state word, a halted CPU still listed as running its partition gives no finding [F]. |
| C6 | **Holds, with two kinds of change in the findings.** No verdict of any method changes over the 99 cases, at either commit, against the v21a run (47374773317) [F]. Findings: in five cases (C2-R11, R13, R31, R32, R37) v22 adds "CPU 0: CPU halted by HAVEN" beside the CPU 0 drift they already had: these mutants make HAVEN panic on CPU 0 [F]; rule H names the cause where v21a named the effect. In C2-W32, v22's M6 on `cortex-a72` adds "CPU 2 PPI 27 ... missing interrupt binding", which M7 reported under both versions: CPU 2 runs B with HAVEN's table set to A (the mutant), its state is `running`, so neither version's P judges it and neither drops the finding; the difference is the GIC's state at the read point, not a rule: the GIC rule is unchanged and no version drops a finding on a running CPU [F, from the code]. It came in both runs with the state writes and in neither v21a run, so it follows the HAVEN build, not chance [I]; why B's timer PPI is off at the read point with the writes is open [?]. Later (2026-12-05): `../20261205-w32-timer/` measured it; the PPI is off when B's first timer interrupt comes before the read, a race whose share moves with the build and the CPU model and varies within one build, so \"not chance\" above is too strong. |
| C7 | **Holds, at the edge.** `src/`, `arch/` and `include/`: +50 lines that are neither blank nor comment-only (+73 with comments), against +20 to +50 [F]. |
| C8 | **Holds.** The review's points and what was done are in the review section above. |
| D1 | **Holds.** The five v22a tests pass with the rest [F]. |
| D2 | **Holds.** The probes at `f4f7611` give the same states and findings as at `97ad2ba`, variant for variant (the C4 and C5 lines above report both) [F]. |
| D3 | **Holds.** The controls and `linux3` at `6cf7c93`: the verdicts of `22afbfc` case for case, no finding on a control. The 99 cases: the verdicts of `22afbfc` and of the v21a baseline case for case; 0 disagreements against the amended `v20-s1.json`; the findings the same as at `22afbfc` case for case, apart from the drift detail now naming the state [F]. M6's median was 1.3 s (1.2 s at `22afbfc`) [F]. |
| D4 | **Does not hold.** v22a's trusted-code change over `22afbfc` is +8 and -8 code lines, net 0, against +5 to +15: the changes were moves (the HALTED and GUEST_OFF writes earlier), not additions; the new observation is in read-back [F]. |

### What this changes

- A CPU HAVEN halts is now visible to read-back as halted, with the
  interrupts it left enabled (C5), where v21a saw a CPU still running its
  partition. In the campaign it names the cause of five existing findings
  (C6).
- Read-back no longer decides "runs no partition" from the partition
  table's 0, which stood for four different things: a stopped or switched-
  off CPU is not judged, a parked or halted one is (C3, C4, C5).
- HAVEN's two records of a CPU (its partition and its state) are checked
  against each other (rule K); no K finding appeared in any run.

The probe (`probe_state.py`) and its workflow (`probe-workflow.yml`) are
kept here as run at `f4f7611`; on the probe branch the workflow sits at
`.github/workflows/probe-state.yml`.
