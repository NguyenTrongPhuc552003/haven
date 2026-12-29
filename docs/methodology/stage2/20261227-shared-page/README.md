# The cluster's shared page on QEMU (W2b, W2c)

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

Run: `run_shared.py HAVEN_REPO OUT [P0,P1,P2,P3,P4]`. Read-back (W2c) uses
`grant-shared.json`: the try bundle's grant (`20261108-el3-readback/
grant-demo-cpus.json`) with the page in both partitions (`"shared": true`),
no HAVEN timer PPI on CPU 2 (B has no budget) and no DMA device (QEMU
before 9.2 has no SMMU stage 2, so HAVEN would withhold it).

| Case | Change | Admission | Expected |
| - | - | - | - |
| P0 | none | passes | the checks below; read-back finds nothing |
| P1 | `HAVEN_SHARED_PAGE_A_RW` (two writers in G) | refuses B | B never starts |
| P2 | seeded: `hv_s2_hw_attrs` maps every region writable (MM1 again) | passes (G has one writer) | A's store takes effect; read-back: access drift and shared writer drift |
| P3 | seeded: writer and reader swapped in G (A writes, B reads) | passes (still one writer) | B's stores denied, A gets no record; read-back: access drift and shared writer drift |
| P4 | seeded S5-2: HAVEN's EL2 code also maps the 2 MiB below A's window, the top of B's RAM, read-only into A (past admission) | passes | A's read below the page is not denied; read-back: extra binding, cross-partition alias (and extent drift, see results) |
| P5 | seeded H5-9 (2026-12-29): QEMU's loader writes seq = 1 into the page before boot | passes | B's `publish_init()` makes the lock even again: A reads two records that keep the writer's invariants and never reports a missing record (no read-back) |

Read-back's relation (`compare_aliases`, `tools/readback/readback.py`): an
alias between partitions is allowed only inside a range both grant as
shared; for each such range, H must give write permission to exactly the
grant's single writer. Unit tests: `tools/readback/test_shared_alias.py`.

## Checks

P0: HAVEN maps the page; A reads B's record twice and B's ticks advance by
at least 500 between the reads; every read keeps the writer's invariants
(beat = ticks / 500, speed = the fold of (ticks / 100) mod 240, seq =
2 x ticks; until 2026-12-29 this check was "even sequence numbers", which
cannot fail because the reader only returns even, stable values: H5-2 of
`../20261229-a5-haven/runners.md`); A's store is denied at IPA 0x7100_0000
(FAR 0x7100_0100, CPU 0), one denial line, decoded as a 4-byte write and
ignored; A sees no effect; A's read 4 KiB below the page is
denied; the host sees the record with rising
ticks; B started; no HAVEN panic.

Read-back counts (all cases with read-back, since 2026-12-29, H5-6): its
finding classes are taken only from a run read at the marker (`trigger`
"marker", not the time limit), without `probe_failure`, with exit 0 for no
findings and 1 for findings; anything else cannot be judged and the check
fails, so a probe failure's empty list no longer passes as "finds
nothing".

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

Read-back and the seeded cases, local 2026-12-27 [F]: P0 read-back
"enforced state matches the grant"; P2 and P3 boot normally (admission
cannot see either fault) and read-back reports access drift and shared
writer drift for both. In P2, A's store into the page takes effect. P3's
first run failed one check written in advance ("A's store took effect"):
B's stores are denied (31 denials logged), so B never publishes and A,
finding no record within 15 s, never tries its store. The expectation was
wrong, not the system; P3 now checks the denials and the missing record.
P4 (S5-2, added 2026-12-29) [F]: A's read 4 KiB below its window is denied
in P0 and not in P4; read-back reports extra binding (IPA 0x70e0_0000 +
4 MiB), two cross-partition aliases (PA 0xa460_0000, B's RAM, and PA
0xa480_0000, the page, which the merged run no longer keeps inside the
share) and extent drift on "A shared page". The expectation written before
the run had the first two classes only: the extra block is contiguous with
A's window in IPA and PA, so read-back sees one 4 MiB run crossing the
grant. The finding is right and more precise than predicted; the
expectation now lists all three.

This is the RQ-A pattern on the use case: two configuration faults that
pass the configuration check, one of which (P3) silently cuts the cluster
off from the HMI, and both found only by reading the enforced state.

## Limits

- Partition A here is the bare-metal guest; Linux reading the page (the
  HMI) is W6.
- QEMU models no caches: on the board, A must map the page cacheable and
  B's writes must be visible to A's cluster (both partitions use Normal
  write-back, inner shareable) [I]; the board run checks it.
- The grant files of the earlier read-back runs do not include the page,
  because the option is off there.
- P2 and P3 are hand-made faults, written by the same author as the
  checker; they enter the evaluation campaign with held-out variants (W4)
  before they count as evidence for RQ-A.
