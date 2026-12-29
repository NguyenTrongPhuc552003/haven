# The cockpit's HMI on QEMU (W6)

**Status:** done 2026-12-29 (owner approved next step 2 that day); CI
passes all ten checks. Design: `docs/architecture/cockpit-demo.md`.
Labels: **[F]** observed, **[I]** inference, **[H]** expectation.

## Question

Can Linux in partition A show what the "instrument cluster" in partition B
publishes, without being able to change it, and does B go on publishing
when Linux crashes?

## Setup

| Part | What |
| - | - |
| HAVEN | qemu-psci, partition A on two vCPUs, `HAVEN_GUEST_B_CLUSTER`, `HAVEN_PART_B_BUDGET_OFF`, `HAVEN_SHARED_PAGE` (built by `run_crash.py`'s `prepare_case`) |
| Partition A | the pinned SDK kernel; /init = `hmi-init.c`; the initramfs holds `/dev/mem` (char 1,1) |
| HMI | `hmi-init.c` maps the page (IPA 0x7100_0000) read-only through `/dev/mem`, reads B's record ten times 0.5 s apart under the sequence lock and prints the gauge; then maps it writable and stores one word 0x100 past the start; then crashes the kernel through sysrq |
| Host | reads the page's PA over QMP twice, 3 s apart, after Linux's panic |

Partition A's device tree does not describe the page: Linux reaches it
only through `/dev/mem`, which `STRICT_DEVMEM` allows for addresses that
are not System RAM [I].

## Checks, written before the first run [H]

1. HAVEN mapped the shared page.
2. The HMI read the cluster's record at least 8 times.
3. B's ticks rose across the HMI's reads.
4. The gauge moved (at least two speed values).
5. Every read was consistent (even sequence numbers). Since 2026-12-29:
   every read keeps the writer's invariants (beat = ticks / 500, speed =
   the fold of (ticks / 100) mod 240, seq = 2 x ticks); the even-number
   check could not fail (H5-2 of `../20261229-a5-haven/runners.md`).
6. HAVEN denied the HMI's store at IPA 0x7100_0000 (a stage-2 permission
   fault from Linux user space).
7. The HMI saw its store had no effect.
8. Linux crashed on request.
9. B went on publishing after the panic (host view, ticks up by at least
   1000 in 3 s).
10. No HAVEN fault.

Run: `run_hmi.py HAVEN_REPO IMAGE OUT`; CI: the `linux-partition` job,
step "Cockpit HMI".

## Results

First CI run (PR #335, 2026-12-29) [F]: 9 of 10 checks passed; check 2
failed with 4 reads of 10. Linux reached /init before B's cluster loop
started (B runs its own tests first, about 4.5 s), so the first six reads
found no record. The reads that came were consistent and live (ticks 18,
522, 1023, 1523; speed 0, 5, 10, 15 km/h; seq even), the store was denied
with no effect, and after the panic the host saw B's ticks go from 2809
to 5809 in 3 s. Change: the HMI waits up to 20 s for the first record
before its ten reads, as an HMI waits for its cluster at power-on. The
check itself is unchanged.

## Limits

- The "dashboard" is console text; the board's HMI draws on the monitor
  (GPU or the UEFI framebuffer) from the same record.
- QEMU models no caches; on the board the HMI's mapping must be cacheable
  and coherent with B's writes, or B must clean the line (W6 on the board).
  Why, in detail (H5-12 of `../20261229-a5-haven/runners.md`) [I]: the
  page is not in partition A's memory map, so arm64 Linux maps it through
  `/dev/mem` as Device memory (`phys_mem_access_prot()` in
  `arch/arm64/mm/mmap.c` returns `pgprot_noncached` for a PFN outside the
  memory map; `O_SYNC` selects write-combine only for PFNs inside it),
  while B writes it as Normal write-back. A non-cacheable reader
  reads memory, not B's cache, and can see stale data until the line is
  written back. The board version needs one of: B cleans the record's line
  to the point of coherency after each update (`dc cvac`; build option
  `HAVEN_SHARED_PAGE_CLEAN`, off by default, which adds it to
  `guest_b_cluster.c`'s `publish()`), or a `reserved-memory` node in A's
  tree plus a driver that maps the page cacheable (Normal WB, inner
  shareable, as B's mapping). QEMU runs cannot tell the two apart.

Second CI run (PR #335, after the change) [F]: all ten checks pass. Ten
reads, ticks 159 to 4670 and speed 1 to 46 km/h, 0 misses, even sequence
numbers; the store denied with no effect; after the panic the host saw
B's ticks go from 5837 to 8836 in 3 s.
