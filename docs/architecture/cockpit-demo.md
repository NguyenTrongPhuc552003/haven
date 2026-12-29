# Cockpit demo: design of W2 to W4

**Status:** design (2026-12-27), after the owner approved the application
direction (a mixed-criticality controller framed as a car cockpit, RQ-A
unchanged; the vault's `APPLICATION-DIRECTION.md` and `RESEARCH_CHARTER.md`
section 15). W1 is `../methodology/stage2/20261227-crash-containment/`.
Labels: **[F]** read in source or observed, **[I]** inference, **[P]**
proposal.

## 1. What the bench shows

Partition B is the "instrument cluster": a 1 kHz loop (W1,
`tests/demos/guest_b_cluster.c`) that drives a GPIO pin and a heartbeat LED
(W3) and publishes its state in a page that Linux in partition A only
reads (W2), so the HMI on the monitor can draw a speed gauge from it. W4
seeds the misconfigurations a business fears in a merged ECU and shows
that read-back catches them while structural checks pass.

## 2. W2: a single-writer shared page

**Today [F]:** `src/core/mm/stage2.c` admits a region only with "no PA
overlap with another partition" (lines 103 to 104, 160), so the same page
cannot be mapped into A and B. qemu-virt reserves `SHARED_PA_BASE`
(4 MiB after B's RAM) and nothing maps it; cix-p1 has no shared memory.

**Proposal [P]:**

| Item | Design |
| - | - |
| Policy | a region may overlap another partition's region only if both carry a shared flag, cover the same PA range exactly, and **at most one of them is writable** (single writer). Any other overlap is refused as today. |
| Mapping | B: Normal WB, RW, never executable. A: Normal WB, read-only, never executable. One 2 MiB block at `SHARED_PA_BASE` (the granule PART_A_RO already uses). |
| Layout | a small record at the start of the page: magic, sequence number, ticks, misses, beat, a "speed" value; B increments the sequence before and after each update (seqlock), A retries on an odd or changed sequence |
| Grant file | the grant JSON gets the region in both partitions with `"shared": true`; `tools/readback/grant.py` learns the field |
| Read-back | a new relation for H: for every shared PA range, exactly one partition's stage-2 descriptors give write permission, and the writer is the one the grant names |
| Host tests | admission accepts the exact single-writer pair; refuses two writers, a size or base mismatch, a shared flag on one side only, and a third partition on the same range |

Why single writer: a page two partitions can both write is a channel
for one to corrupt the other; with one writer, the reader can at worst
see a torn update, which the sequence number detects. [I] This is the
smallest sharing that keeps B's integrity independent of A.

## 3. W3: partition B drives a GPIO bank

| Platform | Device | Plan |
| - | - | - |
| qemu-virt | PL061 at 0x0903_0000 (4 KiB), today in A's device tree for gpio-keys (poweroff) [F: `run_cases.py` uses it as KDAL's GPIO node] | grant the page to B as Device RW; remove the node from A's tree (T must describe G); B writes the data register each period; the host reads the pin state through QEMU (method to confirm: a monitor read of the register or the PL061 trace events) |
| cix-p1 | four Cadence banks `fch_gpio0` to `fch_gpio3` at 0x0412_0000 to 0x0415_0000, 64 KiB each, clock through SCMI [F: `data/common/linux-dts-cix/v7.3`, `sky1.dtsi` 446 to 503] | grant one whole bank to B; which 40-pin header pins sit on it is read from the schematic before the choice; the bank's clock and pin mux are set by firmware or A, so B depends on them [I] |

B's loop sets the pin high at the start of each period and low when its
work is done, so the logic analyzer on the board sees period and
execution time; the heartbeat LED is the bank's next pin, toggled every
500 periods.

## 4. W4: seeded misconfigurations for the use case

Each case passes HAVEN's structural checks and the existing policy tests
by construction, and must be found by read-back (RQ-A's measure).

| Case | Seeded fault | Expected effect without read-back | Read-back relation that should fire |
| - | - | - | - |
| S5-1 | A's mapping of the shared page writable (permission drift, MM1-like) | A can overwrite B's published state | single writer (W2) |
| S5-2 | A's shared mapping 2 MiB longer than granted (size drift into B's RAM) | A reads or writes B's memory | H within G |
| S5-3 | the GPIO bank in A's stage-2 as well as B's | Linux can glitch B's output pin | ownership: one device page, one partition |
| S5-4 | B's GPIO interrupt routed to A's CPU | B misses its input edge, A sees it | GIC routing matches G |
| S5-5 | A's device tree still describes the GPIO bank given to B | Linux probes a device it does not own (faults, or worse with S5-3) | T describes exactly G |

Cases enter the existing campaign (`tools/campaign`) as a new family, with
held-out variants sealed by hash before scoring, as the charter requires.

## 5. Order and size

| Step | Change | Evidence |
| - | - | - |
| W2a | admission rule and host tests | `tests/unit/test_stage2_shared.c` (done 2026-12-27: single-writer pairs admitted; two writers, size or base mismatch, one-sided flag, a third partition and ordinary overlaps refused; Device or executable shared regions and unknown flags invalid; DMA windows never on shared memory; four mutants of the rule killed) |
| W2b | shared region on qemu-virt; B writes, A reads (bare-metal A first, then Linux) | `docs/methodology/stage2/20261227-shared-page/` (done 2026-12-27 with bare-metal A: A reads live records, its store is denied and ignored; two writers refused at boot); Linux as the HMI: `20261229-linux-hmi/` (done 2026-12-29) |
| W2c | read-back's single-writer relation | `tools/readback/test_shared_alias.py` and cases P2, P3 of `20261227-shared-page` (done 2026-12-27: both seeded faults pass admission and are found by read-back) |
| W3 | PL061 to B; A's tree without it | `docs/methodology/stage2/20261227-cluster-gpio/` (done 2026-12-27 with bare-metal A: B drives the pins, A's store is denied; seeded S5-3, the GPIO mapped into A below admission, kills B's outputs and is found only by read-back). A's Linux tree: with W6 |
| W4 | S5-1 to S5-5 in the campaign | seeded runs done 2026-12-29: S5-1 (P2, P3), S5-2 (P4), S5-3 (G1) found only by read-back; S5-5 found by `dt_check.py` before boot, now naming the owner (`tree_check.py`); S5-4 has no QEMU case (B uses no GPIO interrupt). Campaign entry with held-out variants: next |

Each step is one pull request, CI first; the cix-p1 platform files change
only after `data/` is read for the region and the bank (standing rule).
