# Crash containment on QEMU (W1 of the application direction)

**Status:** experiment set up 2026-12-27; results from CI below. Owner
decision of 2026-12-27 (application direction approved: a mixed-criticality
controller framed as a car cockpit, RQ-A unchanged). Labels: **[F]** observed
or read, **[I]** inference, **[H]** hypothesis.

## Question

When Linux in partition A crashes, does partition B's control loop keep
running, while the same loop run as a Linux process stops with the kernel?
This is scene S3 of the application demo ("the cluster survives the
infotainment crash"), here on QEMU before the board.

## Setup

| Part | What |
| - | - |
| HAVEN | qemu-psci, `HAVEN_PART_A_VCPUS=2`, `HAVEN_GUEST_B_CLUSTER=ON`; case K1 adds `HAVEN_PART_B_BUDGET_OFF=ON` |
| Partition A | the pinned ELMOS SDK kernel (as `../20261112-multi-vcpu-n/run_n.py`), /init = `crash-init.c` |
| Partition B | `tests/demos/guest_b.*` as before, then on vCPU 0 the 1 kHz loop of `tests/demos/guest_b_cluster.c` (absolute virtual-timer deadlines, WFI between periods), status record `guest_b_cluster` read over QMP |
| Baseline loop (C0) | the same 1 kHz loop as a Linux process forked by `crash-init.c` (1 ms sleep per period, a "LOOP-LINUX beat" line every 500 periods) |
| Crash | after 8 s, `crash-init.c` writes `c` to `/proc/sysrq-trigger` (the kernel's own crash); if that fails it exits, which also panics the kernel |

Run: `run_crash.py HAVEN_REPO IMAGE OUT [K1,K0]`. B is sampled for 3 s
before the crash and for 3 s from 0.5 s after the panic line.

## Cases

| Case | Partition B's CPU budget | Why |
| - | - | - |
| K1 | none (`HAVEN_PART_B_BUDGET_OFF`) | the cockpit configuration: the critical partition owns its CPU and is not throttled |
| K0 | HAVEN's default, 2 ms per 10 ms | the existing configuration, to show what a budget meant for a 1 kHz loop |

## Checks (each case)

1. HAVEN started partition B.
2. Linux reached /init.
3. The baseline loop ran in Linux (at least two LOOP-LINUX beats before the crash).
4. Linux crashed on request (the crash line and `Kernel panic - not syncing`).
5. B's cluster record is present and running.
6. B kept running after the panic: K1 at least 1000 periods in 3 s, K0 at
   least 200 (1 until 2026-12-29, which a loop that stalls after one
   period also passes; CI measured about +890 for K0: H5-10 of
   `../20261229-a5-haven/runners.md`).
7. The Linux loop stopped with the kernel: no LOOP-LINUX beat after the panic line.
8. No HAVEN fault.

Reported, not judged: B's periods per host second and missed periods
before and after the crash, B's lateness histogram, the Linux loop's beats.

## Change to HAVEN for this scene

`HAVEN_PART_B_BUDGET_OFF` (off by default) leaves partition B's CPUs
without HAVEN's time budget. Observed locally on 2026-12-27 [F] with the
bare-metal partition A (`scripts/qemu/partition-b-check.py`, cortex-a72,
QEMU 8.2): with the default budget B's virtual-timer latency probe gave an
average of 3.99 ms and a maximum of 9.1 ms over 500 samples (duty 199
per mille); with the budget off, 0.20 ms and 2.1 ms (duty 990 per mille).
Both runs passed all ten partition B checks. [I] A budget on a partition
that owns its CPU only adds a hold of 8 ms in every 10 ms; for a 1 kHz loop
that means most periods are missed, which K0 is there to show.

## Results

CI, `linux-partition` job, step "Crash containment" (QEMU 8.2.2 on
ubuntu-24.04, SDK kernel 6.18.0, cortex-a72) [F]. Runs 52129077989 (K1
only; K0's build failed on a shared build tree, fixed) and the run after
(both cases). Numbers are B's record over QMP, 3 s windows.

| Case | Linux | B before the crash | B after the crash | B lateness (whole run) | Linux loop |
| - | - | - | - | - | - |
| K1, B without a budget (first run) | sysrq crash at 9 s, panic | 1000 periods/s, 0 missed | 999 periods/s, 4 missed | max 3.1 ms; 7851 under 100 us, 261 under 1 ms, 2 under 10 ms | 12 beats, none after the panic |
| K1 (second run) | same | 1000 periods/s, 0 missed | 998 periods/s, 5 missed | max 2.8 ms; 8122 under 100 us, 47 under 1 ms, 10 under 10 ms | 11 beats, none after the panic |
| K0, B with the 2 ms per 10 ms budget | same | 296 periods/s, 2117 missed in 3 s | 296 periods/s, 2117 missed in 3 s | max 9.6 ms; 1301 under 100 us, 676 under 10 ms | 11 beats, none after the panic |

Reading [F]: in both cases partition B's loop kept its rate across Linux's
kernel panic, and the same loop as a Linux process stopped at the panic.
With HAVEN's default budget, B handled about 30 % of its periods before
and after the crash alike: the loss comes from B's own budget, not from
Linux. [I] For a cockpit cluster the budget belongs on the rich partition,
not on the critical one; K1 is the configuration the demo uses.

The second run failed check 4 once: the init's "crashing partition A"
line was still in the tty buffer when the kernel panicked (the kernel's
"sysrq: Trigger a crash" and panic lines were there). Check 4 now accepts
the kernel's sysrq line, and the init waits 100 ms after its own line.

## Limits

- QEMU timing is the host's (TCG, host threads): the numbers show that B
  runs and roughly how often, not real-time behaviour. The board measures
  the loop with a logic analyzer on a GPIO pin (W3, W5).
- The Linux kernel's panic loop keeps partition A's CPUs busy; on QEMU each
  vCPU is a host thread, so B is not slowed by A's spin except through the
  host. On the board, A's CPUs spinning share the L3 and memory with B
  (scene S2's question).
- S4 (Linux reboots while B continues) needs a partition restart, which
  HAVEN does not have (W7, parking lot).
