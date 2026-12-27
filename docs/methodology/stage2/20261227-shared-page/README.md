# The cluster's shared page on QEMU (W2b)

**Status:** done 2026-12-27; local run and CI. Design:
`docs/architecture/cockpit-demo.md` section 2; the admission rule is W2a
(`tests/unit/test_stage2_shared.c`). Labels: **[F]** observed, **[I]**
inference.

## Question

Can partition B (the "instrument cluster") publish its state in a page
that partition A reads but cannot write, with HAVEN's stage-2 admission
refusing a second writer?

## Setup

| Part | What |
| - | - |
| Build | qemu-psci with `HAVEN_GUEST_B_CLUSTER`, `HAVEN_PART_B_BUDGET_OFF`, `HAVEN_SHARED_PAGE`; P1 adds `HAVEN_SHARED_PAGE_A_RW` |
| Page | PA 0xA480_0000, 2 MiB (`SHARED_PAGE_*`, `src/platform/qemu-virt/memory.h`); B at IPA 0x6400_0000 read-write, A at IPA 0x7100_0000 read-only, both flagged `HV_REGION_SHARED` |
| Writer | B's cluster loop publishes ticks, misses, beat and a gauge value (0 to 120 and back over 24 s) every period, under a sequence lock (`tests/demos/guest_shared.h`) |
| Reader | bare-metal A (`tests/demos/guest_a_shared.c`): waits for the record, reads it twice 1 s apart, then stores one word at IPA 0x7100_0100 and reads it back |
| Host | reads the page's PA over QMP every 0.5 s |

Run: `run_shared.py HAVEN_REPO OUT [P0,P1]`.

## Checks

P0: HAVEN maps the page; A reads B's record twice with even sequence
numbers and B's ticks advance by at least 500 between the reads; A's store
is denied at IPA 0x7100_0000 (FAR 0x7100_0100, CPU 0), decoded as a 4-byte
write and ignored; A sees no effect; the host sees the record with rising
ticks; B started; no HAVEN panic.

P1 (negative control): admission refuses partition B ("partition B stage-2
mapping failed", HAVEN panic), B never starts, and the host never sees
B's record.

## Results

Local, 2026-12-27 (QEMU 8.2.2, cortex-a72, a two-core host) [F]: all ten
P0 checks and all three P1 checks pass. A's reads: ticks 3 then 811 (seq
6 then 1622, misses 0 then 192, beat 0 then 1, speed 0 then 8 km/h). The
misses come from the host (two cores for four QEMU vCPUs), not from the
page. CI: the step "Shared page (single writer) and its negative control"
in the `arm64-qemu` job.

## Limits

- Partition A here is the bare-metal guest; Linux reading the page (the
  HMI) is W6.
- QEMU models no caches: on the board, A must map the page cacheable and
  B's writes must be visible to A's cluster (both partitions use Normal
  write-back, inner shareable) [I]; the board run checks it.
- Read-back of the page's permissions (H: exactly one writer) is W2c; the
  grant files of the existing read-back runs do not include the page,
  because the option is off there.
