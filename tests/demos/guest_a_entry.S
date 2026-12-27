/* SPDX-License-Identifier: Apache-2.0 */
/*
 * tests/demos/guest_a_entry.S
 *
 * Minimal bare-metal EL1 stub for Partition A.
 *
 * Haven ERETSs into this code at IPA 0x40000000 with:
 *   SPSR_EL2 = 0x3C5  (EL1h, all DAIF masked)
 *   ELR_EL2  = 0x40000000
 *   SP_EL1   set to top of partition A IPA space
 *
 * What this stub does:
 *   1. Initialises the EL1 stack.
 *   2. Prints "PARTITION_A: Hello from partition A (EL1 guest)\r\n" via PL011.
 *   3. Reads from IPA 0x60000000 (Partition B's IPA base) - this must trigger
 *      a stage-2 fault which Haven catches, logs, skips, and returns here.
 *   4. Prints "PARTITION_A: Post-fault check OK\r\n" to confirm Haven handled
 *      the fault and resumed execution.
 *   5. Runs the DMA test (guest_a_dma.c) with the entry argument Haven
 *      passed in x0 (bit 0: the DMA grant is in force).
 *   6. Runs the interrupt test (guest_a_irq.c): the UART interrupt it owns
 *      must arrive through the virtual CPU interface.
 *   7. Halts with WFI loop.
 *
 * PL011 UART at IPA 0x09000000 (identity-mapped from partition.c).
 * PL011 data register is at offset 0x00; busy flag at UARTFR (offset 0x18)
 * bit 5 (TXFF).  We poll TXFF before each byte to avoid overrun.
 */

#define UART_BASE    0x09000000
#define UART_DR      0x00   /* Data Register */
#define UART_FR      0x18   /* Flag Register */
#define UART_FR_TXFF (1 << 5)

/* Stack at top of partition A IPA DRAM (passed as SP_EL1 by haven) */

        .section ".text.entry", "ax"
        .global _guest_start
        .type   _guest_start, %function

_guest_start:
        /* Keep Haven's entry argument (x0) */
        adr     x1, _guest_arg
        str     x0, [x1]

        /* Set up a local stack in case the linker SP_EL1 is 0 */
        adr     x0, _guest_stack_top
        mov     sp, x0

        /* Caches on: EL1 identity map (tests/demos/guest_mmu.c) */
        bl      guest_mmu_enable

        /* Print greeting */
        adr     x0, msg_hello
        bl      uart_puts

        /* Deliberate cross-partition access: read from Partition B IPA */
        mov     x1, #0x6000
        lsl     x1, x1, #16        /* x1 = 0x60000000 (PART_B_IPA_BASE) */
        ldr     x0, [x1]           /* stage-2 fault -> Haven logs + skips */

        /* If Haven advanced ELR_EL2 by 4 we resume here */
        adr     x0, msg_post_fault
        bl      uart_puts

        /* DMA through the SMMU, if granted */
        adr     x1, _guest_arg
        ldr     x0, [x1]
        bl      guest_a_dma_test

        /* Interrupt delivery: the UART interrupt (SPI 33) is ours */
        bl      guest_a_irq_test
        bl      guest_a_duty_test
#ifdef GUEST_SHARED_PAGE
        /* The cluster's shared page (guest_a_shared.c, W2b) */
        bl      guest_a_shared_test
#endif
#ifdef GUEST_A_GPIO_POKE
        /* B's GPIO, which A must not reach (guest_a_shared.c, W3) */
        bl      guest_a_gpio_poke
#endif
        bl      guest_a_load

_guest_halt:
        wfi
        b       _guest_halt

/* -----------------------------------------------------------------------
 * uart_puts(x0 = pointer to NUL-terminated string)
 * Clobbers: x0, x1, x2, x3
 * ----------------------------------------------------------------------- */
uart_puts:
        mov     x2, x0
        mov     x3, #UART_BASE
1:
        ldrb    w0, [x2], #1
        cbz     w0, 2f
        /* Poll TXFF until transmit FIFO has space */
3:      ldr     w1, [x3, #UART_FR]
        tst     w1, #UART_FR_TXFF
        b.ne    3b
        str     w0, [x3, #UART_DR]
        b       1b
2:
        ret

/* -----------------------------------------------------------------------
 * Strings
 * ----------------------------------------------------------------------- */
        .section ".rodata", "a"
msg_hello:
        .asciz  "PARTITION_A: Hello from partition A (EL1 guest)\r\n"
msg_post_fault:
        .asciz  "PARTITION_A: Post-fault check OK\r\n"

/* -----------------------------------------------------------------------
 * 4 KB stack for the guest stub
 * ----------------------------------------------------------------------- */
        .section ".bss", "aw"
        .align  3
_guest_arg:
        .space  8

        .section ".bss.stack", "aw"
        .align  12
_guest_stack:
        .space  4096
_guest_stack_top:
