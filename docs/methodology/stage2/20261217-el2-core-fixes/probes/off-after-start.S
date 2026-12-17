/* SPDX-License-Identifier: Apache-2.0 */
/* Partition A probe (20261217-el2-core-fixes, row C1): vCPU 1 calls
 * CPU_OFF as soon as it starts; vCPU 0 then asks AFFINITY_INFO(1) and
 * CPU_ON(1) again. From the core review (2026-12-13). */
        .text
        .global _start
_start:
        /* vCPU 0: CPU_ON(vCPU 1, entry = sec) */
        movz    x0, #0x0003
        movk    x0, #0xC400, lsl #16
        mov     x1, #1
        adr     x2, sec
        mov     x3, #0
        hvc     #0
        /* wait for vCPU 1's CPU_OFF to complete */
        movz    x9, #0x0000
        movk    x9, #0x0400, lsl #16
1:      subs    x9, x9, #1
        b.ne    1b
        /* AFFINITY_INFO_64(vCPU 1, level 0): PSCI says 0 = ON, 1 = OFF */
        movz    x0, #0x0004
        movk    x0, #0xC400, lsl #16
        mov     x1, #1
        mov     x2, #0
        hvc     #0
        /* CPU_ON(vCPU 1) again: expect SUCCESS if state were right */
        movz    x0, #0x0003
        movk    x0, #0xC400, lsl #16
        mov     x1, #1
        adr     x2, sec2
        mov     x3, #0
        hvc     #0
        movz    x9, #0x0000
        movk    x9, #0x0400, lsl #16
2:      subs    x9, x9, #1
        b.ne    2b
        /* SYSTEM_OFF */
        movz    x0, #0x0008
        movk    x0, #0x8400, lsl #16
        hvc     #0
3:      b       3b
sec:    /* vCPU 1: switch itself off at once, as Linux's cpu_die_early does */
        movz    x0, #0x0002
        movk    x0, #0x8400, lsl #16
        hvc     #0
4:      b       4b
sec2:   b       sec2
