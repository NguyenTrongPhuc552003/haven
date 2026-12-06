# Why list-register waits became more frequent (Q2b) (design)

**Status:** design and expectations, 2026-12-06, before the probe.
Owner-approved 2026-12-06: "Approve" (a probe for why waits for a free
list register became more frequent). Labels: **[F]** fact, **[I]**
inference, **[P]** proposal, **[?]** open.

## The question

`../20261124-lr-overflow/` (haven #227) let a hardware interrupt that
finds no free list register (LR) wait for the maintenance interrupt
instead of being disabled. With two LRs (`-DHAVEN_TEST_LRS=2`) and Linux
on two vCPUs, a hardware interrupt waited in 10 of 20 boots after the
change (Q2b), against 1 of 23 before it (E0), both on the Mac with QEMU
11.1.3 [F]. A temporary log showed one such wait: CPU 0's timer, PPI 27,
with both LRs holding pending SGIs 0 and 1 [F]. Why the rate rose is open
[?]; the thesis cites the LR record.

## Hypotheses

- **H-count:** the two counts are not the same event. E0 counted only
  "no LR Invalid"; after the change `lr_waited` also counts an interrupt
  whose own vINTID is still Active in an LR (`hv_lr_choose`'s "a copy
  active: wait") [F, the code]. If most waits are copies, the rise is a
  change of definition.
- **H-timing:** the overflow is a race between Linux's SGIs filling both
  LRs and the timer firing; any HAVEN change shifts QEMU TCG's timing, as
  C2-W32 showed (`../20261205-w32-timer/`: 25, 0 or 12 of 25 by build and
  CPU model) [I].
- **H-struct:** the change itself keeps LRs full longer (for example,
  SGIs that wait in the request word refill both LRs at each maintenance
  interrupt) [?].

## Probe

On one CI runner (Ubuntu's QEMU 8.2.2), Linux on 2 vCPUs, two LRs, 25
boots per cell, `probe_q2b.py` (kept here), the same pinned kernel and
`kdal.ko` for both builds:

| Build | What it counts |
| - | - |
| before: `f7ccbc0` (main before #227) with E0's own probe patch (`../20261124-lr-overflow/e0/probe.patch`) | hardware interrupts that found no LR Invalid (`hw-no-lr`) |
| after: today's `main` with a probe classification | each wait as **full** (no LR Invalid), **copy** (its vINTID already in an LR) or other, and the LR contents at the last full wait |

Each build runs on two CPU models, `cortex-a72` and `max`.

## Expectations

| Row | Check | Expected |
| - | - | - |
| Y1 | the probe | 100 boots reach KDAL's demand with counts for both CPUs; "after" boots have no "not delivered" line; a "before" boot has one exactly when its `hw-no-lr` is above 0 |
| Y2 | H-count | not predicted [?]: the share of "after" waits that are **copy**. If most are copies, H-count explains the rise |
| Y3 | full waits, before against after, per CPU model | the boots with a full wait (before: `hw-no-lr` > 0; after: full > 0) are counted per cell. **Decision rule:** H-struct is supported only if "after" has more such boots than "before" on both CPU models, each by at least 5 of 25; if the order differs between the models, or the gap is smaller, H-timing is the better account |
| Y4 | what fills the LRs | at the last full wait, the two LRs' vINTIDs and states are recorded; SGIs (vINTID below 16) are expected in most [P] |
| Y5 | cost | none to HAVEN: nothing merges but this record |

## Limits known now

- Ubuntu's QEMU 8.2.2, not the Mac's 11.1.3 where E0 and Q2b ran; the
  comparison is within this runner.
- "before" uses E0's patch, which counts at injection; "after" counts at
  the wait. Both count one event per hardware interrupt that found no LR.
- 25 boots per cell resolve a difference of about 5 boots only roughly.

## Deviation found in the first run (47623441220), before the second

1. **Linux does not boot with `-cpu max` under HAVEN.** In both `max`
   cells, all 25 boots ran into the free boot's 120 s limit without KDAL's
   demand and without HAVEN's counter lines, for the build before the LR
   change and for today's `main` alike [F]. Why is not known [?]; the
   C2-W32 probe ran `max` with HAVEN's own test guests, not Linux. The
   second CPU model is therefore `cortex-a57` (Armv8.0, GICv3 CPU
   interface, as `cortex-a72`), run for both builds at the same commits;
   Y3's decision rule applies to `cortex-a72` and `cortex-a57`. The `max`
   boot failure goes to the parking lot as its own question.

## Results (2026-12-06)

Runs: 47623441220 (`cortex-a72`, and the `max` cells of the deviation)
and 47628078935 (`cortex-a57`), Ubuntu's QEMU 8.2.2, 25 boots per cell.
"before" built `f7ccbc0` with E0's patch; "after" built `1250d2b` and
`38e7feb`, which differ from each other in documents only [F, `git diff`
over `src`, `arch`, `include` and `CMakeLists.txt` is empty].

| Build | CPU model | Boots with a full wait | Full waits | Copy waits | Boots that reached the demand | "not delivered" |
| - | - | - | - | - | - | - |
| before | `cortex-a72` | 9 of 25 | 9 | (not counted) | 25 | 9, the same boots |
| after | `cortex-a72` | 13 of 25 | 18 | 0 | 25 | 0 |
| before | `cortex-a57` | 13 of 23 counted, 15 of 25 with the line | 14 | (not counted) | 23 | 15 |
| after | `cortex-a57` | 13 of 25 | 18 | 0 | 25 | 0 |

| Row | Result |
| - | - |
| Y1 | **Holds for "after", not for "before" on `cortex-a57`.** "after": 50 of 50 boots reached the demand with counts for both CPUs and no "not delivered" line [F]. "before", `cortex-a72`: "not delivered" in exactly the 9 boots with `hw-no-lr` above 0 [F]. "before", `cortex-a57`: 2 of 25 boots stalled at the 120 s limit with "PPI 27 on CPU 0 not delivered" and no demand, so they have no counts [F]; the other 23 match run for run. The `max` cells: deviation 1. |
| Y2 | **H-count rejected.** Not one of the 36 "after" waits was a copy; every one found both LRs in use [F]. |
| Y3 | **H-struct not supported; H-timing is the better account.** On `cortex-a72` "after" has 4 more boots with a full wait than "before" (13 against 9); on `cortex-a57` the same 13, or 2 fewer if "before"'s 2 stalled boots are counted (15) [F]. Neither model shows the 5-boot gap the rule asks for, and the sign differs [F]. On this runner the build before the change already overflowed in 9 to 15 of 25 boots, against 1 of 23 for the same build and patch on the Mac in E0 [F]: the rise from E0 to Q2b follows the environment (QEMU 11.1.3 on the Mac, 8.2.2 here) and the timing of the moment, not the change [I]. |
| Y4 | **Holds.** At the last full wait the LRs held pending SGIs 0 and 1 in 26 of 29 CPU reports, and SGI 5 (pending or active) with SGI 0 or 1 in the other 3 [F]; the waiting interrupt was always PPI 27, the virtual timer [F]. |
| Y5 | **Holds.** Nothing merged but this record [F]. |

### What this changes

- The LR record's open question is answered: the waits did not become more
  frequent because of the change; with two LRs, Linux's two IPIs pending
  at once fill both LRs often, and how often depends on the emulator and
  its timing. A note there points here.
- **New evidence for the change itself [F]:** before it, 2 of 25 boots on
  `cortex-a57` stalled after HAVEN disabled CPU 0's timer, which E0 never
  saw ("no stall" in E0's H1). After it, 0 of 50 boots on the two working
  models stalled. Disabling an undeliverable timer is not only a lost
  interrupt; it can stop a Linux boot.
- Linux under HAVEN on `-cpu max` does not boot (deviation 1); parked as
  its own question.
