/* SPDX-License-Identifier: Apache-2.0 */
/* Partition A probe (20261217-el2-core-fixes, row C2): vCPU 0 starts
 * vCPU 1 and calls CPU_OFF; vCPU 1 asks AFFINITY_INFO(0), CPU_ON(0),
 * then SYSTEM_OFF. From the core review (2026-12-13). */
        .text
        .global _start
_start: /* vCPU 0: start vCPU 1, then switch itself off (cpu0 offline) */
        movz x0, #0x0003
        movk x0, #0xC400, lsl #16
        mov  x1, #1
        adr  x2, sec
        mov  x3, #0
        hvc  #0
        movz x0, #0x0002
        movk x0, #0x8400, lsl #16
        hvc  #0
1:      b 1b
sec:    /* vCPU 1: wait, then bring vCPU 0 back (cpu0 online) */
        movz x9, #0x0000
        movk x9, #0x0400, lsl #16
2:      subs x9, x9, #1
        b.ne 2b
        movz x0, #0x0004
        movk x0, #0xC400, lsl #16
        mov  x1, #0
        mov  x2, #0
        hvc  #0
        movz x0, #0x0003
        movk x0, #0xC400, lsl #16
        mov  x1, #0
        adr  x2, _start
        mov  x3, #0
        hvc  #0
        movz x0, #0x0008
        movk x0, #0x8400, lsl #16
        hvc  #0
3:      b 3b
