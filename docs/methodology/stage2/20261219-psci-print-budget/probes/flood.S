/* SPDX-License-Identifier: Apache-2.0 */
/* Partition A probe (20261219-psci-print-budget, rows F1 and F2): vCPU 0
 * calls PSCI_VERSION 5000 times, then SYSTEM_OFF. */
        .text
        .global _start
_start:
        movz x9, #5000
1:      movz x0, #0x0000                /* PSCI_VERSION */
        movk x0, #0x8400, lsl #16
        mov  x1, x9                     /* the call's number, counting down */
        hvc  #0
        subs x9, x9, #1
        b.ne 1b
        movz x0, #0x0008                /* SYSTEM_OFF */
        movk x0, #0x8400, lsl #16
        hvc  #0
2:      b    2b
