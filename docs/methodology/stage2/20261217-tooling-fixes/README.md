# Tooling and board-path fixes from the independent review (design and expectations)

Owner on 2026-12-13: stabilize the ecosystem before the board. An
independent read-only review of HAVEN's tooling and the cross-repository
seams (2026-12-13, at e1aef81) reported HT-01 to HT-14 and XC-1 to XC-18
(owner's records, `STABILIZATION.md`). This record fixes the small ones
that need no owner decision and prepare the board kit. **[F]** observed,
**[I]** inference, **[P]** proposal or prediction.

Left for later: the board kit itself (`board-kit.yml`, the board device
tree in CI) gets its own record; the campaign's M2 and M4 verdicts on a
QEMU failure (HT-05) change a thesis metric and get their own record;
`release.sh` (HT-04), `configs/` and the `Dockerfile` (HT-13) wait for the
owner's decision; the read-back version is not changed here except for
T5's error path.

| Row | Finding | Proposal [P] |
| - | - | - |
| T1 | HT-01, XC-14: two files are named `grant-cixp1-v1.json`; the one the board plan and `test_board_dump.py` use has no `maintenance_ppi`, so read-back on the board would report HAVEN's maintenance PPI 25 as nine findings; the test cannot see it because its dump never enables PPI 25 [F] | one canonical board grant, `configs/cix-p1/grant-cixp1-v2.json`: the partition-B grant plus `maintenance_ppi: 25`; the test enables PPI 25 on every CPU that runs a partition, as HAVEN does, and uses it |
| T2 | HT-02, XC-7: CI never builds the cix-p1 EFI loader; `build.sh` always adds the seed loaders, which must never reach a board [F] | CI builds `PLATFORM=cix-p1` with `SEEDS=no`; only `haven-probe.efi` and `haven-boot.efi` come out |
| T3 | HT-03: the `arm64-cix-p1` preset builds HAVEN without partition A's device tree IPA (no vGIC for A), though the board loader always loads Linux; the right options exist only in one CI step [F] | a preset `arm64-cix-p1-linux` (DTB IPA 0x1_1000_0000, 8 vCPUs), used by that CI step |
| T4 | HT-06: r1-demo's privacy probes read any failed anonymous fetch as "private" [F] | the anonymous fetch of a tag that exists must fail with an access error (401, 403, 404, "unauthorized", "denied", "not found": a registry may hide a private tag as absent); any other failure fails the step; the authenticated fetch must succeed first (positive control) |
| T5 | HT-09: a board dump with a missing register word crashes read-back with exit 1, the "findings" code [F] | a missing word is a probe failure (exit 2) naming the address |
| T6 | HT-10: `scripts/dev/test.sh` lacks four tests CTest runs (`test_boot_layout`, `test_boot_layout_cix`, `test_gicr_frames`, `test_lr`) [F] | add them as CTest builds them |
| T7 | HT-11: `try.sh` exits 0 even when a step crashes [F] | it exits 1 when any step's tool exits with a code other than its expected 0 or 1 (crash, probe failure) |
| T8 | XC-2: HAVEN's demand parser drops the timestamped `KDAL-DEMAND| ` lines the pinned KDAL init writes [F] | `linux2.demand` also reads those lines, as KDAL's `demand-extract.py` does |
| T9 | HT-14, XC-15: README and r1-demo's default name `try-20261115.1` (`try-20261205.1` is published); README says read-back v6 and "no Linux guest"; `cix-p1-loading.md` says HAVEN loads at 0x8000_0000 | correct them |

## Expectations

| Row | Check | Expected |
| - | - | - |
| X1 | `test_board_dump.py` with the v2 grant and PPI 25 enabled | passes (0 findings for the matching dump; the core-8 PPI still found); with the old 11-23 grant and PPI 25 enabled, 9 findings (shown in a test) |
| X2 | CI step for the cix-p1 loader | `haven-probe.efi`, `haven-boot.efi`; no `seed` file |
| X3 | CI step with the new preset | builds; same image as the old ad-hoc options (`cmp`) |
| X4 | T4 | read in the workflow; it runs with the next r1-demo run (freeze check, 2027-01-18) |
| X5 | read-back unit test: a dump without one GICD word | exit 2, "probe failure", the address |
| X6 | `scripts/dev/test.sh` | runs the four tests; all pass |
| X7 | `try.sh` | the same output on QEMU 8.2.2 as before; exit 0 on a good run; exit 1 when a tool crashes (shown with a missing image) |
| X8 | campaign unit tests and a demand test on a tagged log | the tagged log gives the same JSON as KDAL's extractor |
| X9 | every CI job | passes |

## Results (pull request #288)

| Row | Result |
| - | - |
| X1 | holds: `test_board_dump.py` passes with the v2 grant and PPI 25 enabled; the v1 grant gives exactly nine findings, "CPU 0 to 8 PPIs: interrupt enable drift" [F] |
| X2 | holds: `haven-probe.efi` (37791 bytes) and `haven-boot.efi` (40130 bytes), no seed file (locally and in CI) [F] |
| X3 | holds: the preset's image equals the ad-hoc options' image (`cmp`) [F] |
| X4 | not yet run: with the next r1-demo run |
| X5 | holds: a dump without GICD word 10 of the group-modifier registers raises a probe failure naming its address [F] |
| X6 | holds: `scripts/dev/test.sh` runs the four tests and exits 0 [F] |
| X7 | holds: on QEMU 8.2.2 the same output as before plus the "read at: marker" lines, exit 0; with an image moved away, exit 1 naming the two steps whose tools exited 2 [F] |
| X8 | holds: `test_linux2` passes with the tagged-log case [F] |
| X9 | holds: every CI job passes [F] |
