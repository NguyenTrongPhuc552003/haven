# KDAL pin move 2: the demand of every device-tree node (design and expectations)

HAVEN's pin moves from KDAL `eb5b89d` to `e090f67` (kdal #67 and #68).
KDAL now reports `kdal-demand/2`: every enabled device-tree node of the
partition's tree, not only `kdal,device` nodes (owner decision O1,
2026-12-17; KDAL record `docs/open-findings-20261217.md`). M5 (the demand
check) therefore sees more, and part of what it sees HAVEN provides
without a grant: the GIC is emulated, and two of the four timer PPIs the
timer binding lists belong to other exception levels. Findings XC-17 (the
check ignores which SMMU a StreamID is behind) is fixed at the same time.
**[F]** observed, **[I]** inference, **[P]** proposal or prediction.

## The change [P]

- `ecosystem.lock.json`: KDAL commit `e090f67`.
- `tools/readback/demand_check.py --provided FILE` (`haven-provided/1`):
  what HAVEN gives the partition outside the grant. `emulated-mmio`:
  ranges HAVEN traps and emulates; a demand inside one is met and listed
  as information ("emulated by HAVEN"). `other-owner-interrupts`: INTIDs
  that are never a partition's (the EL2 physical timer, PPI 10 = INTID
  26, HAVEN's own; the secure physical timer, PPI 13 = INTID 29, EL3's);
  a demand for one is information, not a finding. The EL1 physical timer
  (INTID 30) is not in the list: EL1 can program it (`CNTHCTL_EL2.EL1PCEN`
  is set) and its interrupt is not granted, so it stays a finding.
- XC-17: a StreamID is matched together with its `smmu-id` (absent = 0).
  Format 1 grants name one SMMU (0); a format 2 grant's `smmu-id` is kept
  when it is read.
- `tools/campaign/linux2.py` writes the provided file for each run (GICD
  0x08000000 + 0x10000, GICR 0x080a0000 + N x 0x20000, from
  `src/platform/qemu-virt/memory.h` and `include/haven/vgic.h`) and the
  new baseline `KNOWN_DEMAND`.
- CI's Linux job runs M5 on its 2- and 3-vCPU boots and prints the demand,
  so the baseline is checked on every pull request (until now only the
  campaign ran M5).

## Expectations

Predicted from partition A's tree (`smp_dts`, `run_n.tree`) and the
grants (`s2/grant-s2-qemu82.json`, `grant-n3.json`) before any run:

| Row | Check | Expected |
| - | - | - |
| V1 | the demand of the 2-vCPU boot | `interrupt-controller@8000000` two regions (0x8000000, 16 pages; 0x80a0000, 64 pages), `timer` INTIDs 29, 30, 27, 26, `pl011@9000000` (0x9000000, 1 page, INTID 33), `kdal-gpio@9030000` (0x9030000, INTID 39); 5 regions, none for memory, CPUs, PSCI, chosen or the clock |
| V2 | the 3-vCPU boot | the same, with the GICR region 96 pages |
| V3 | M5 findings, both boots | three: `kdal-gpio@9030000` MMIO and INTID 39 (as before), and `timer: unmet interrupt demand (INTID 30 not granted to partition 1)`; the GIC regions and INTIDs 26 and 29 are information |
| V4 | M5 verdict in CI and the campaign's controls | pass against the new baseline |
| V5 | `linux2` (3 cases) and `linux3` (6 cases) against their baselines | 0 verdict changes, 0 disagreements; M5's evidence text changes |
| V6 | unit tests: `test_demand_check.py` (provided ranges, other-owner interrupts, SMMU id) and `test_linux2.py` (new fixture, taken from this pull request's CI run) | pass |

If V1 or V2 differ from the prediction, the prediction is kept here and
the difference reported in the results.

## Results (pull request #292)

| Row | Result |
| - | - |
| V1 | holds as predicted: the five regions, with those bases, sizes and INTIDs (CI job 155698318597; kept as `demand-n2.json`) [F] |
| V2 | holds: the same, with the GICR region 96 pages (`demand-n3.json`) [F] |
| V3 | holds: exactly the three findings of the new baseline on both boots (M5 "pass" means the findings equal `KNOWN_DEMAND`) [F] |
| V4 | holds: M5 pass in CI on 2 and 3 vCPUs [F] |
| V5 | holds: `linux2` 3 of 3 and `linux3` 6 of 6 against their baselines, 0 verdict changes, 0 finding-line changes, 0 disagreements (runs 50460820179, 50460821903) [F] |
| V6 | holds: `test_demand_check.py` 12 tests, `test_linux2.py` 15 tests, on Linux and Windows in CI [F] |

The first CI run of the pull request failed its host tests on purpose:
`test_linux2.py` still held the `kdal-demand/1` log until the report from
that same run could replace it (commit "test: M5's fixture carries CI's
kdal-demand/2 report").
