/* SPDX-License-Identifier: Apache-2.0 */
/* Partition A probe (20261220-r2-el2-minors, rows P1 and P2): vCPU 0 of
 * two calls PSCI_VERSION 100 times (past the 64 full lines), then CPU_ON
 * for an MPIDR the partition does not have, then CPU_OFF (denied: vCPU 0
 * runs on HAVEN's boot CPU), then SYSTEM_OFF. */
        .text
        .global _start
_start:
        movz x9, #100
1:      movz x0, #0x0000                /* PSCI_VERSION */
        movk x0, #0x8400, lsl #16
        mov  x1, x9
        hvc  #0
        subs x9, x9, #1
        b.ne 1b
        movz x0, #0x0003                /* CPU_ON (64-bit) */
        movk x0, #0xc400, lsl #16
        mov  x1, #7                     /* no such vCPU */
        mov  x2, #0
        mov  x3, #0
        hvc  #0
        movz x0, #0x0002                /* CPU_OFF */
        movk x0, #0x8400, lsl #16
        hvc  #0
        movz x0, #0x0008                /* SYSTEM_OFF */
        movk x0, #0x8400, lsl #16
        hvc  #0
2:      b    2b
