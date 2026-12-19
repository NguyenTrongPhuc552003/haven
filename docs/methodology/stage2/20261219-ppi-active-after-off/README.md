# A hardware interrupt left active by CPU_OFF (design and expectations)

Finding HC-06 of the independent review of 2026-12-13 (owner's records,
`STABILIZATION.md`). **[F]** observed, **[I]** inference, **[P]** proposal
or prediction.

## The problem

HAVEN injects a partition's hardware interrupts with `ICH_LR.HW = 1`: the
physical interrupt stays active (EOImode 1, priority dropped at EL2) until
the guest deactivates the virtual one, which deactivates the physical one
through the link. When a vCPU calls CPU_OFF with such an interrupt still
in a list register (pending or active), HAVEN switches the CPU off
(`hv_partition_vcpu_off`, `hv_arch_cpu_off_self`) without deactivating it,
and the next start zeroes the list registers (`hv_arch_phys_irq_cpu_init`).
The link is lost and the physical interrupt stays active: a PPI never
fires again on that CPU, an SPI never again anywhere [I, from the code;
the review's reading]. The same holds for the interrupts that wait for a
free list register (`lr_wait`): they were acknowledged at EL2 already.

**Observed first [F].** Before this record was written, one run of the
probe below on `main` (`3c80bc1`) gave: vCPU 1 acknowledged
INTID 27 (`x1=0xa000001b`) and called CPU_OFF; started again, it armed its
timer and got no interrupt before its time limit (`x1=0xb0000000`).

## The change [P]

- `hv_arch_phys_irq_cpu_quiesce()` (`arch/arm64/irq.c`), called on the CPU
  that goes off before PSCI CPU_OFF: every list register with `HW = 1` and
  a state other than invalid has its physical INTID deactivated
  (`ICC_DIR_EL1`), and so has every interrupt waiting for a list register;
  then the list registers, the active priorities and the wait set are
  cleared.
- `hv_arch_phys_irq_cpu_init()`: the CPU's own SGIs and PPIs are made
  inactive (`GICR_ICACTIVER0`) when it starts, as the distributor's SPIs
  are at boot (`gic_v3.c`), in case a CPU went off without the step above.

## Expectations

Probe `probes/vtimer-off.S` with `run_probe.py` (QEMU 8.2.2, qemu-psci,
partition A with 2 vCPUs): vCPU 1 takes PPI 27 and calls CPU_OFF from the
handler without deactivating it; vCPU 0 starts it again; vCPU 1 arms its
timer and waits. The control (`--control`) deactivates before CPU_OFF.

| Row | Check | Expected |
| - | - | - |
| P1 | probe on `main`, 3 runs | 3 of 3: first life `0xa000001b`, second life `0xb0000000` (no interrupt) |
| P2 | control on `main`, 3 runs | 3 of 3: second life `0xc000001b` (the interrupt came): the re-start path works when the interrupt was deactivated, so P1 is the stuck active state |
| P3 | probe with the change, 3 runs | 3 of 3: second life `0xc000001b` |
| P4 | control with the change, 3 runs | 3 of 3: `0xc000001b`, unchanged |
| P5 | CI (every boot; Linux in partition A on 2 and 3 vCPUs with its hotplug test) and the campaign's `linux2`, `linux3` and controls against their baselines | pass; 0 verdict changes |

## Results (pull request #295)

| Row | Result |
| - | - |
| P1 | holds: 3 of 3, first life `0xa000001b`, second life `0xb0000000` (with the one run before this record: 4 of 4) [F] |
| P2 | holds: 3 of 3, second life `0xc000001b` [F] |
| P3 | holds: 3 of 3, second life `0xc000001b`; again 3 of 3 on each of the two later commits (unsigned shift counts for the quality gate) [F] |
| P4 | holds: 3 of 3, `0xc000001b` [F] |
| P5 | holds: CI's boots pass; controls 6 of 6, `linux2` 3 of 3, `linux3` 6 of 6 against their baselines, 0 verdict changes, 0 disagreements (runs 50461217205, 50461218867, 50461220866) [F] |

What the probe does not separate [I]: P3 has both parts of the change.
On QEMU the deactivation on the way off is enough on its own reading (the
redistributor keeps its state while the CPU is off, so nothing else clears
the active bit); the clear at start-up is there for a CPU that goes off
without the first step, and for hardware whose redistributor may come back
in any state. Neither part was run alone.
