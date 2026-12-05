/* SPDX-License-Identifier: Apache-2.0 */
/*
 * Each CPU's lifecycle state (docs/methodology/stage2/20261205-cpu-state/).
 *
 * One 32-bit word per CPU (hv_cpu_lifecycle, arch/arm64/irq.c), written only by
 * that CPU at each transition through hv_arch_set_cpu_state(). Read-back
 * reads the words from memory and judges each granted CPU by its state; its
 * unit tests read the values below from this file, so a number cannot
 * change on one side only.
 *
 * Not the start-up handshake word (hv_cpu_state[] and HV_CPU_* in
 * arch/arm64/include/asm/cpu_map.h, smp.c), a protocol between a secondary
 * and the primary; this word only records, for read-back.
 */
#ifndef HAVEN_CPU_STATE_H
#define HAVEN_CPU_STATE_H

#define HV_CPU_STATE_OFF 0U /* never started */
#define HV_CPU_STATE_SETUP 1U /* in HAVEN, before its partition */
#define HV_CPU_STATE_RUNNING 2U /* entered its partition */
#define HV_CPU_STATE_PARKED 3U /* set-up failed, or told ABORT */
#define HV_CPU_STATE_GUEST_OFF 4U /* switched off by its guest (CPU_OFF) */
/* its partition stopped: SYSTEM_OFF or RESET, a stop request, a stage-2 abort */
#define HV_CPU_STATE_STOPPED 5U
/* hv_panic, or an EL2 exception HAVEN cannot handle */
#define HV_CPU_STATE_HALTED 6U

#endif /* HAVEN_CPU_STATE_H */
