/* SPDX-License-Identifier: Apache-2.0 */
/* Partition A probe (20261219-ppi-active-after-off, rows P1 to P3).
 * vCPU 1 takes its virtual timer interrupt (PPI 27, which HAVEN injects
 * with HW = 1) and calls CPU_OFF from the handler without deactivating
 * it, as a CPU that dies inside an interrupt handler would. vCPU 0 then
 * starts vCPU 1 again; vCPU 1 arms its timer and waits for the interrupt.
 * Assembled with --defsym EOI=1 (the control), vCPU 1 deactivates the
 * interrupt before CPU_OFF.
 * Results go out as PSCI_VERSION calls, which HAVEN prints with x1:
 *   x1 = 0xA00000nn  first life, acknowledged INTID nn
 *   x1 = 0xC00000nn  second life, acknowledged INTID nn (the interrupt came)
 *   x1 = 0xB0000000  second life, no interrupt before the time limit */
        .text
        .global _start
_start: /* vCPU 0 */
        movz x0, #0x0003                /* CPU_ON(vCPU 1, sec) */
        movk x0, #0xC400, lsl #16
        mov  x1, #1
        adr  x2, sec
        mov  x3, #0
        hvc  #0
        movz x9, #0x0000                /* let vCPU 1 take the interrupt and go off */
        movk x9, #0x0800, lsl #16
1:      subs x9, x9, #1
        b.ne 1b
        movz x0, #0x0003                /* CPU_ON(vCPU 1, sec2) */
        movk x0, #0xC400, lsl #16
        mov  x1, #1
        adr  x2, sec2
        mov  x3, #0
        hvc  #0
        movz x9, #0x0000
        movk x9, #0x1000, lsl #16
2:      subs x9, x9, #1
        b.ne 2b
        movz x0, #0x0008                /* SYSTEM_OFF */
        movk x0, #0x8400, lsl #16
        hvc  #0
3:      b    3b

/* vCPU 1: vectors in x0, then its GIC view and timer */
setup:
        msr  vbar_el1, x0
        isb
        mov  x1, #0x7                   /* ICC_SRE_EL1: system registers */
        msr  s3_0_c12_c12_5, x1
        isb
        movz x1, #0x0000                /* vGICR of vCPU 1, SGI frame */
        movk x1, #0x080d, lsl #16
        mov  w2, #(1 << 27)
        str  w2, [x1, #0x180]           /* ICENABLER0: forget the old state */
        str  w2, [x1, #0x100]           /* ISENABLER0: PPI 27 on */
        dsb  sy
        mov  x1, #0xff
        msr  s3_0_c4_c6_0, x1           /* ICC_PMR_EL1 */
        mov  x1, #1
        msr  s3_0_c12_c12_7, x1         /* ICC_IGRPEN1_EL1 */
        movz x1, #0x0000                /* CNTV_TVAL_EL0: about 1 ms at 62.5 MHz */
        movk x1, #0x0001, lsl #16
        msr  cntv_tval_el0, x1
        mov  x1, #1
        msr  cntv_ctl_el0, x1           /* enabled, not masked */
        isb
        msr  daifclr, #2
        ret

sec:    adr  x0, vectors1
        bl   setup
4:      wfi
        b    4b

sec2:   adr  x0, vectors2
        bl   setup
        movz x9, #0x0000
        movk x9, #0x0800, lsl #16
5:      subs x9, x9, #1
        b.ne 5b
        msr  daifset, #2
        movz x1, #0xB000, lsl #16       /* no interrupt in time */
        b    report_off

irq1:   mrs  x1, s3_0_c12_c12_0         /* ICC_IAR1_EL1, not deactivated */
        msr  cntv_ctl_el0, xzr
.ifdef EOI                              /* control: deactivated before CPU_OFF */
        msr  s3_0_c12_c12_1, x1         /* ICC_EOIR1_EL1 */
.endif
        movk x1, #0xA000, lsl #16
        b    report_off

irq2:   mrs  x3, s3_0_c12_c12_0         /* ICC_IAR1_EL1 */
        msr  cntv_ctl_el0, xzr
        msr  s3_0_c12_c12_1, x3         /* ICC_EOIR1_EL1 */
        mov  x1, x3
        movk x1, #0xC000, lsl #16

report_off:
        movz x0, #0x0000                /* PSCI_VERSION, x1 = result */
        movk x0, #0x8400, lsl #16
        hvc  #0
        movz x0, #0x0002                /* CPU_OFF */
        movk x0, #0x8400, lsl #16
        hvc  #0
6:      b    6b

        .balign 2048
vectors1:
        .rept 5
        .balign 128
        b    .
        .endr
        .balign 128                     /* current EL, SPx, IRQ (0x280) */
        b    irq1
        .rept 10
        .balign 128
        b    .
        .endr

        .balign 2048
vectors2:
        .rept 5
        .balign 128
        b    .
        .endr
        .balign 128
        b    irq2
        .rept 10
        .balign 128
        b    .
        .endr
