# MIGRATE_INFO_UP_CPU answers vCPU 0's affinity, not its raw MPIDR (design and expectations)

Finding R2-H1 of the independent review of 2026-12-20. **[F]** observed,
**[S]** source, **[I]** inference, **[P]** prediction.

## The problem

Record `20261217-el2-core-fixes` (C2) made HAVEN answer, for a partition
with several vCPUs, MIGRATE_INFO_TYPE = 1 (a uniprocessor Trusted OS that
does not migrate) and MIGRATE_INFO_UP_CPU = vCPU 0's MPIDR, and CPU_OFF
from vCPU 0 = DENIED, because vCPU 0 runs on HAVEN's boot CPU. The idea:
Linux learns that CPU 0 hosts the "Trusted OS" and refuses to take it
offline (`psci_tos_resident_on()`, `-EPERM`) before asking PSCI [S, Linux
6.6 `arch/arm64/kernel/psci.c`].

`src/core/exc/psci.c` answers `v->mpidr[0]`, read from VMPIDR_EL2, which
has bit 31 set (RES1): 0x80000000 on QEMU [F, read; `tests/unit/test_psci.c`
asserts 0x80000000]. Linux's `psci_init_migrate()` rejects any answer with
bits outside `MPIDR_HWID_BITMASK` ("MIGRATE_INFO_UP_CPU reported invalid
physical ID") and leaves no resident CPU [S, Linux 6.6
`drivers/firmware/psci/psci.c`]. CPU 0 then stays hot-pluggable: taking it
offline reaches `cpu_die()`, PSCI CPU_OFF is DENIED, and `cpu_die()` ends
in `BUG()` [S, `arch/arm64/kernel/smp.c`]. C9's prediction that Linux
reports the Trusted OS as resident was never checked (the job prints only
markers) [F, the record's C9 result].

## The change [P]

`*ret = v->mpidr[0] & HV_PSCI_MPIDR_AFF_MASK` (Aff3 to Aff0, the mask
CPU_ON already uses), and `test_psci.c` wants 0x0 for vCPU 0 on QEMU.

## Expectations

Probe: `run_hotplug.py` from `probe-workflow.yml`, the pinned SDK kernel,
2 vCPUs, cortex-a72, QEMU 8.2.2, 3 boots per row; `/init` =
`probes/hotplug-init.c`.

| Row | Check | Expected |
| - | - | - |
| U1 | `main` | `PSCI-LOG` shows "MIGRATE_INFO_UP_CPU reported invalid physical ID (0x80000000)" and no "Trusted OS resident"; CPU 1 off and on: 0 and 0; taking CPU 0 off crashes Linux in partition A (a kernel BUG or panic line, no HOTPLUG-PROBE line) [P]; 3 of 3 |
| U2 | the change | "Trusted OS resident on physical CPU 0x0"; `HOTPLUG-PROBE: cpu1_off=0 cpu1_on=0 cpu0_off=-1` (EPERM); no crash line; 3 of 3 |
| U3 | the change with the answer unmasked (`control`) | as U1 |
| U4 | host tests, builds, the quality gate | pass; `test_psci` wants 0x0 |
| U5 | CI and campaign controls, `linux2`, `linux3` | pass; 0 verdict changes |

At `main` the `control` job cannot run (the masked line is not there yet)
and is expected to stop at its assertion.

## Results (pull request #313)

Probe runs 50650645139 (`main` plus this record) and 50650671531 (the
change), 3 boots per job.

| Row | Result |
| - | - |
| U1 | holds: "psci: MIGRATE_INFO_UP_CPU reported invalid physical ID (0x80000000)"; taking CPU 0 off ends in "kernel BUG at arch/arm64/kernel/smp.c:385!" and "Kernel panic - not syncing: Attempted to kill the idle task!", no HOTPLUG-PROBE line; 3 of 3 [F]. The `control` job stopped at its assertion, as expected |
| U2 | holds with one detail: "psci: Trusted OS resident on physical CPU 0x0"; `cpu1_off=0 cpu1_on=0`; no crash; 3 of 3. `cpu0_off=-2` (ENOENT), not -1: with a resident Trusted OS, `cpu_psci_cpu_can_disable()` is false, so Linux gives CPU 0 no `online` file at all (`setup.c`: `hotpluggable = cpu_can_disable()`) [F; S, Linux 6.6] |
| U3 | holds: as U1, 3 of 3 [F] |
| U4 | holds: `test_psci` passes wanting 0x0; CI 50650675494 passes (builds, gate) [F] |
| U5 | holds: controls 6 of 6, `linux2` 3 of 3, `linux3` 6 of 6, 0 verdict changes (runs 50650673104, 50650675321, 50650677738) [F] |
