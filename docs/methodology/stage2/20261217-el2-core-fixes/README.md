# EL2 core fixes from the independent review (design and expectations)

Owner on 2026-12-13: stabilize the ecosystem before the board ("call in
more subagents ... hidden bugs and errors ... before our SBC arrives").
An independent read-only review of HAVEN's EL2 core (2026-12-13, at
e1aef81) reported 13 findings, HC-01 to HC-13, listed in the owner's
records (`STABILIZATION.md`). This record fixes the eight that need no
board and no design decision. **[F]** observed, **[I]** inference,
**[S]** from a source, **[P]** proposal or prediction.

Left for later, with the reason: HC-06 (active state after CPU_OFF and
CPU_ON) and HC-08 (SMMU GBPA before disable) are small but change the GIC
and SMMU drivers' bring-up order and come with their own record; HC-07
(ACTLR_EL2 and TIDCP) needs the board's ACTLR values first, or Linux may
trap on a register HAVEN then cannot answer; HC-09 (PSCI log rate) changes
evidence lines the records rely on; HC-10 (SPE row) joins the CPU-feature
desk check when the board's ID registers are known.

## Problems and proposals

**C1, HC-01: a vCPU that switches itself off right after starting stays
ON.** The CPU that issued CPU_ON writes ON or OFF into the vCPU table
after `hv_partition_start_vcpu` returns, and that function prints a line
after the new vCPU is already running. A vCPU that calls CPU_OFF in that
window is marked OFF and then overwritten with ON; AFFINITY_INFO says ON
and every later CPU_ON answers ALREADY_ON. Linux's `cpu_die_early` does
exactly this when a secondary fails its feature check, plausible on a
partition that mixes A520 and A720 cores [I]. The review showed it with
`probes/off-after-start.S` and a 5.2 ms delay standing in for the line at
115200 baud [F]; this record re-ran it at `main` (3 of 3, below).
**[P]** The starter changes the state only while it is still ON_PENDING.

**C2, HC-02: CPU_OFF from vCPU 0 parks HAVEN's boot CPU for good.**
`hv_psci_call_vcpus` accepts it; HAVEN cannot switch CPU 0 off, so it
parks it with interrupts masked; CPU_ON for vCPU 0 is refused, partition
A's interrupts stay routed to CPU 0, and a later stop reports CPU 0 as not
stopped [F] (`probes/vcpu0-off.S`, 3 of 3 at `main`). arm64 Linux lets a
user write 0 to `cpu0/online`.
**[P]** For a partition with several vCPUs: MIGRATE_INFO_TYPE answers 1
(a uniprocessor Trusted OS that cannot migrate) and MIGRATE_INFO_UP_CPU
answers vCPU 0's MPIDR, which is how PSCI tells an OS that one CPU must
not be switched off; Linux then refuses to take vCPU 0 offline
(`psci_tos_resident_on`) [S, Linux drivers/firmware/psci and
arch/arm64/kernel/psci.c]. A CPU_OFF from vCPU 0 that comes anyway is
answered DENIED and the vCPU keeps running.

**C3, HC-03: SErrors are dropped silently.** With no handler, an SError
from a lower EL is counted and the guest resumes; HAVEN's own
asynchronous aborts surface at the first ERET and look like the guest's
[F]. **[P]** Print ESR, ELR and the CPU for the first four SErrors on each
CPU, then only count them.

**C4, HC-04: the redistributor wake-up waits without a limit.** The boot
CPU wakes all redistributors, also those of cores still off under TF-A,
and polls ChildrenAsleep for ever [F]. On GIC-700 a powered-down core's
redistributor may never answer [H]. **[P]** Wait at most 100 ms, then
print which CPU and leave its SGI and PPI set-up out.

**C5, HC-05: the SMMU event-queue interrupt goes to MPIDR 0.** On CIX P1
that is logical CPU 1, partition A's vCPU 1, not the boot CPU [F].
**[P]** Route it to logical CPU 0's MPIDR.

**C6, HC-11: partition entry leaves x4 to x30 holding EL2 values** [F].
**[P]** Zero them before ERET.

**C7, HC-12: stage-2 mapping does not refuse an IPA at or above 2^39**,
which would alias into low IPAs [F]. **[P]** Refuse it as the DMA path
already does.

**C8, HC-13: partition B does not retry CPU_ON on ALREADY_ON**, unlike
partition A; UEFI may hold secondaries [H]. **[P]** Use A's retry.

## Expectations

| Row | Check | Expected |
| - | - | - |
| C1 | `run_probes.py --uart-delay`, `off-after-start`, 3 runs | `main`: AFFINITY_INFO(1) -> 0x0 and the second CPU_ON -> 0xfffffffffffffffc (ALREADY_ON) in 3 of 3 (seen, below); fixed: AFFINITY_INFO(1) -> 0x1 and the second CPU_ON -> 0x0 in 3 of 3 |
| C1n | the same without `--uart-delay` | 0x1 and 0x0 on both builds (the review's negative control) |
| C2 | `run_probes.py`, `vcpu0-off`, 3 runs | `main`: "CPU 0 not switched off; parked", CPU_ON(0) -> 0xfffffffffffffffa, "did not stop: 0" (seen, below); fixed: CPU_OFF from vCPU 0 -> 0xfffffffffffffffd (DENIED), no "parked" line, AFFINITY_INFO(0) -> 0x0, "partition 1 stopped on CPUs 0 1; did not stop: none" |
| C2h | host test `test_psci` | MIGRATE_INFO_TYPE 1 and MIGRATE_INFO_UP_CPU = vCPU 0's MPIDR with several vCPUs; 2 and NOT_SUPPORTED with one (unchanged); CPU_OFF from vCPU 0 -> DENIED, from vCPU 1 -> STOP_VCPU |
| C3 to C8 | no QEMU run shows them (QEMU's GIC wakes at once, MPIDR 0 is the boot CPU, no SError, no IPA above 2^39, no held CPU) | every CI job passes as on `main`; the cix-p1 builds compile |
| C9 | Linux in partition A (`linux-partition` job, cortex-a72 and `max`, N = 2 and 3) | all markers as on `main`; Linux's log now also says the Trusted OS is resident on vCPU 0 [P] |
| C10 | campaign: controls (`boot`), `linux2`, `linux3` | no verdict changes against the baselines, 0 disagreements |
| C11 | trusted code | about +50 lines in `arch/`, `src/`, `drivers/`, `include/` |

## Results at `main` (before the change)

`run_probes.py --uart-delay`, local QEMU 8.2.2:

- `off-after-start`: `PSCI AFFINITY_INFO ... x1=0x1 -> 0x0` and `PSCI CPU_ON ... x1=0x1 -> 0xfffffffffffffffc`, 3 of 3 [F].
- `vcpu0-off`: `vCPU 0 stopped by PSCI CPU_OFF; CPU 0 switched off`, `CPU 0 not switched off; parked`, `PSCI CPU_ON ... x1=0x0 -> 0xfffffffffffffffa`, `partition 1 stopped on CPUs 1; did not stop: 0`, 3 of 3 [F].

## Results after the change (pull request #287)

| Row | Result |
| - | - |
| C1 | holds: with `--uart-delay`, AFFINITY_INFO(1) -> 0x1 and the second CPU_ON -> 0x0, 3 of 3 [F] |
| C1n | holds: without the delay, the same, 3 of 3 [F] |
| C2 | holds: CPU_OFF from vCPU 0 -> 0xfffffffffffffffd (DENIED), no "parked" line, AFFINITY_INFO(0) -> 0x0, "partition 1 stopped on CPUs 0 1; did not stop: none", 3 of 3 [F]; CPU_ON(0) answers ALREADY_ON, as it should for a running vCPU |
| C2h | holds: `test_psci` passes, the new case written and failing first [F] |
| C3 to C8 | holds: every CI job passes, including the three cix-p1 builds; the quality gate first flagged two signed shift counts (fixed, values unchanged) [F] |
| C9 | holds for the markers: Linux in partition A, cortex-a72 and `max`, N = 2 and 3, all markers [F]; the Trusted OS line is not in the job's log (it prints only the markers), so that part of the prediction is unchecked |
| C10 | holds: controls, `linux2` and `linux3` against the baselines: 0 verdict changes, 0 finding-line changes, 0 disagreements (runs 50073715186, 50073719734, 50073725421) [F] |
| C11 | over the estimate: +106 and -10 code lines, of which 27 are the register clears of C6 [F] |
