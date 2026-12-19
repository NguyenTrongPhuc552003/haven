# A guest cannot flood HAVEN's console with PSCI calls (design and expectations)

Finding HC-09 of the independent review of 2026-12-13 (owner's records,
`STABILIZATION.md`). **[F]** observed, **[I]** inference, **[P]** proposal
or prediction.

## The problem

`hv_psci_handle()` (`src/core/exc/el2_exceptions.c`) prints one line per
PSCI call, without a limit. The console is shared by HAVEN and both
partitions and `hv_printk` holds the print lock for each line [I, read]:
a partition calling PSCI in a loop fills the UART and delays every other
print, the other partition's included.

**Observed first [F].** Before this record, the probe below on `main`
(`2c0f7f1`): 5000 PSCI_VERSION calls and SYSTEM_OFF gave 5001 full lines,
332217 bytes of UART, 2.0 s from boot to SYSTEM_OFF (QEMU 8.2.2, TCG).

## The change [P]

Per physical CPU, the first 64 PSCI calls are printed in full, as now;
after that one line per 1024 calls ("HAVEN: PSCI cpu=N: 1024 more calls
not printed, last NAME -> RET"). SYSTEM_OFF and SYSTEM_RESET are always
printed: they end the partition, so each comes once. The counters are per
CPU (each CPU handles its own traps), so no lock is added.

Every record probe makes fewer than 20 PSCI calls per CPU, and CI's Linux
boots (8 vCPUs at most) fewer than 64 per CPU [I, from the probes and the
boot logs]: their lines do not change.

## Expectations

| Row | Check | Expected |
| - | - | - |
| F1 | the flood probe on `main` | 5001 full lines (as observed above) |
| F2 | the flood probe with the change | 64 full lines for PSCI_VERSION plus SYSTEM_OFF (65), 4 summary lines (calls 65 to 5000: 4936, a line per 1024), UART well under 10 KB |
| F3 | the HC-06 probe (`20261219-ppi-active-after-off`) with the change | its PSCI lines as before: second life `0xc000001b`, 3 of 3 |
| F4 | CI boots; the campaign's controls, `linux2` and `linux3` against their baselines | pass; 0 verdict changes |

## Results (pull request #303)

| Row | Result |
| - | - |
| F1 | holds: 5001 full lines, 332217 bytes, at `main` (the run before this record) [F] |
| F2 | holds: 65 full lines (64 PSCI_VERSION and SYSTEM_OFF), 4 summary lines ("cpu=0: 1024 more calls not printed, last PSCI_VERSION -> 0x10000"), 6178 bytes, 1.0 s to SYSTEM_OFF against 2.0 s [F] |
| F3 | holds: the HC-06 probe, second life `0xc000001b` in 3 of 3 [F] |
| F4 | holds: CI passes (host tests on Linux and Windows, every boot); controls 6 of 6, `linux2` 3 of 3, `linux3` 6 of 6 against their baselines, 0 verdict changes, 0 disagreements (runs 50497093945, 50497095803, 50497097839) [F] |
