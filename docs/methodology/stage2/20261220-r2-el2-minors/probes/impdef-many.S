/* SPDX-License-Identifier: Apache-2.0 */
/* Partition A probe (20261220-r2-el2-minors, rows L1 and L2): vCPU 0, at
 * EL1, reads L2CTLR_EL1 six times, then reads four other IMPLEMENTATION
 * DEFINED registers of QEMU's cortex-a72 and writes one, then calls
 * SYSTEM_OFF. Under TIDCP each access traps to HAVEN. */
        .text
        .global _start
_start:
        mov  x9, #6
1:      mrs  x1, s3_1_c11_c0_2          /* L2CTLR_EL1, six times */
        subs x9, x9, #1
        b.ne 1b
        mrs  x2, s3_1_c15_c2_0          /* CPUACTLR_EL1 */
        mrs  x3, s3_1_c15_c2_2          /* CPUMERRSR_EL1 */
        mrs  x4, s3_1_c11_c0_3          /* L2ECTLR_EL1 */
        mrs  x5, s3_1_c15_c2_3          /* L2MERRSR_EL1 */
        msr  s3_1_c11_c0_3, x4          /* L2ECTLR_EL1, written back */
        movz x0, #0x0008                /* SYSTEM_OFF */
        movk x0, #0x8400, lsl #16
        hvc  #0
2:      b    2b
