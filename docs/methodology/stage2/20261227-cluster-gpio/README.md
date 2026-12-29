# The cluster's GPIO on QEMU (W3, S5-3)

**Status:** done 2026-12-27; local run and CI. Design:
`docs/architecture/cockpit-demo.md` sections 3 and 4. Labels: **[F]**
observed, **[I]** inference.

## Question

Can partition B own an output device (the "instrument cluster's" pins)
so that Linux's partition cannot disturb it, and does read-back find a
HAVEN fault that hands the device to partition A as well?

## Setup

| Part | What |
| - | - |
| Build | as `../20261227-shared-page` P0, plus `HAVEN_GUEST_B_GPIO` |
| Device | QEMU virt's PL061 GPIO, one 4 KiB page at 0x0903_0000, identity mapped into B as Device RW (`PART_B_GPIO_*`, `src/platform/qemu-virt/memory.h`) |
| B | each period of the cluster loop writes pin 0 = period parity (a 500 Hz square wave for 1 kHz) and pin 1 = heartbeat (ticks / 500, 1 Hz) through the PL061's masked data address (`tests/demos/guest_b_cluster.c`) |
| A | bare metal; after its shared-page test it stores 0 into GPIODIR once (`guest_a_gpio_poke`), which would turn B's outputs into inputs |
| Host | samples GPIODIR and GPIODATA over QMP every 20 ms or so: the stand-in for the board's logic analyzer |
| Read-back | against `grant-cluster.json` (`grant-shared.json` plus the GPIO page for B), memory read after A's store |

Run: `run_gpio.py HAVEN_REPO OUT [G0,G1]`.

## Cases

| Case | Change | Expected |
| - | - | - |
| G0 | none | A's store denied at IPA 0x0903_0000 on CPU 0; GPIODIR stays 0x3; pin 0 keeps toggling; pin 1 toggles over the run; read-back finds nothing |

Changes of 2026-12-29 (`../20261229-a5-haven/runners.md`): the denial is
one anchored line (IPA 0x9030000, FAR 0x9030400, CPU 0), not two
substrings that could come from two lines (H5-10); read-back's verdict
needs exit 0 or 1 to agree with its findings, no `probe_failure` and a
read at the marker (H5-6); the host's samples count as "before A's store"
only up to the first log read that shows "PARTITION_A: GPIO write
attempted", which A prints before the store, and the pins are read before
the log that labels them. The switch used to be "GPIO poke done", printed
after the store, so in G1 the last "before" samples could already show
GPIODIR 0 (CI, PR #341, 2026-12-29). The after-window is 3 s from that
same log read.
| G1 | seeded S5-3: HAVEN's EL2 code also maps the GPIO page into A with `hv_arch_stage2_map`, past `hv_stage2_map_partition`'s checks (the try bundle's "EL2 maps B" pattern) | B still starts (admission never saw the mapping); A's store lands and GPIODIR becomes 0, so B's pins stop driving; read-back: extra binding (A) and cross-partition alias (A and B) |

## Results

Local, 2026-12-27 (QEMU 8.2.2, cortex-a72) [F]: G0 9 of 9 checks, G1 7 of 7.
In G0 the host took 266 samples before A's store and 140 after; GPIODIR
was 0x3 in all of them. In G1, GPIODIR read 0 after A's store: the cluster's
outputs were dead while both partitions kept running and reported nothing
wrong, and only read-back named the cause. CI: the step "Cluster GPIO" in
the `arm64-qemu` job.

## S5-5: partition A's Linux tree describes B's GPIO (2026-12-29)

`tree_check.py`, before any boot [F]: partition A's tree of the Linux
runs (case B0 of `20261106-linux-chain-cases`) carries KDAL's node on the
PL061. Against `grant-l4.json` alone (T0), `dt_check.py` reports its
registers and SPI 39 as not granted to partition 1, as in every Linux run
so far. Against the cockpit's grant, which gives the PL061 and SPI 39 to
partition B (T1), the same findings now end "granted to partition 2":
`dt_check.py` and `demand_check.py` name the partition that holds a range
or an SPI another partition's tree or driver claims (unit tests in
`tools/readback/test_dt_check.py` and `test_demand_check.py`). This is
T against G across partitions: the tree is wrong before Linux starts, and
the check says whose device it is.

## Limits

- QEMU's PL061 has no pin timing; the host's samples show that pin 0 moves
  and that pin 1 beats, not when. The board measures both with the logic
  analyzer.
- On the CIX P1 the bank's clock and pin mux are set by firmware or by
  partition A [I]; this QEMU case has no such dependency.
- The other ways to give A the device (a second region in A's list, a DMA
  BAR placed over it) are refused by stage-2 admission, so G1 uses the one
  path admission cannot see: a mapping made below it.
