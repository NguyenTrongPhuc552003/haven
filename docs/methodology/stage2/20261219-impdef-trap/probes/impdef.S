/* SPDX-License-Identifier: Apache-2.0 */
/* Partition A probe (20261219-impdef-trap, rows I1 and I2): vCPU 0, at
 * EL1 with its MMU off, reads two IMPLEMENTATION DEFINED registers that
 * QEMU's cortex-a72 implements (L2CTLR_EL1, CBAR_EL1), writes a third
 * (CPUECTLR_EL1, its own value back), prints the values on partition A's
 * PL011 and calls SYSTEM_OFF. Under HCR_EL2.TIDCP = 1 each access traps to
 * HAVEN, which reads as zero and ignores writes. */
        .equ UART, 0x09000000
        .text
        .global _start
_start:
        movz x20, #(UART >> 16), lsl #16
        mrs  x1, s3_1_c11_c0_2          /* L2CTLR_EL1 */
        mrs  x2, s3_1_c15_c3_0          /* CBAR_EL1 */
        mrs  x3, s3_1_c15_c2_1          /* CPUECTLR_EL1 */
        msr  s3_1_c15_c2_1, x3          /* written back unchanged */
        mov  x19, x1
        adr  x0, s_l2
        bl   puts
        mov  x0, x19
        bl   puthex
        mov  x19, x2
        adr  x0, s_cbar
        bl   puts
        mov  x0, x19
        bl   puthex
        mov  x19, x3
        adr  x0, s_ectlr
        bl   puts
        mov  x0, x19
        bl   puthex
        adr  x0, s_nl
        bl   puts
        movz x0, #0x0008                /* SYSTEM_OFF */
        movk x0, #0x8400, lsl #16
        hvc  #0
1:      b    1b

/* putc(w0): wait while the TX FIFO is full (FR.TXFF, bit 5), then write DR */
putc:   ldr  w9, [x20, #0x18]
        tbnz w9, #5, putc
        str  w0, [x20]
        ret
/* puts(x0): a NUL-terminated string */
puts:   mov  x10, x30
        mov  x11, x0
2:      ldrb w0, [x11], #1
        cbz  w0, 3f
        bl   putc
        b    2b
3:      mov  x30, x10
        ret
/* puthex(x0): 0x and 16 hex digits */
puthex: mov  x10, x30
        mov  x12, x0
        mov  w0, #'0'
        bl   putc
        mov  w0, #'x'
        bl   putc
        mov  x13, #60
4:      lsr  x14, x12, x13
        and  x14, x14, #0xF
        cmp  x14, #10
        add  x0, x14, #'0'
        add  x15, x14, #('a' - 10)
        csel x0, x15, x0, hs
        bl   putc
        subs x13, x13, #4
        b.pl 4b
        mov  x30, x10
        ret

s_l2:    .asciz "IMPDEF-PROBE: L2CTLR_EL1="
s_cbar:  .asciz " CBAR_EL1="
s_ectlr: .asciz " CPUECTLR_EL1="
s_nl:    .asciz "\r\n"
