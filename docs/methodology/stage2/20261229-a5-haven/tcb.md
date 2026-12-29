# A5 audit, HAVEN's EL2 code (findings H5-3, H5-4, H5-7, H5-8)

Status: done 2026-12-29 (branch `a5-haven-tcb`). Findings from the
independent read-only audit of HAVEN at 6cdceb0; fixed on top of f722c1e.
The other two pull requests of the same audit have their own records in
this folder (`runners.md`, `tools.md`).

Tags: [F] fact read from the tree or a run, [I] inference, [A] assumption.

## H5-3: admission did not protect HAVEN's own memory and MMIO (medium)

**What was wrong [F].** `check_other_partitions()` and
`hv_stage2_partition_contains_pa()` in `src/core/mm/stage2.c` compared a
region only with other partitions. A partition region (or, through it, a DMA
window) over HAVEN's image and table pool (qemu-virt `HAVEN_LOAD_PA`
0x8000_0000), the GIC distributor, ITS or redistributors, the SMMU, or
HAVEN's console was accepted. The audit's harness mapped the image and the
GIC distributor into partition 1 and got `HV_OK`.

**Fix.** A table of reserved PA ranges in `stage2.c`, built from the
platform's `memory.h` (the same platform choice as `partition.c`), and
refusal (`HV_EPERM`) of any region in `validate_new_regions()` (so both
`hv_stage2_map_partition()` and `hv_stage2_add_regions()`) and of any DMA
window in `hv_stage2_partition_contains_pa()` that overlaps one:

| Platform | Reserved range | Source |
| - | - | - |
| both | `HAVEN_LOAD_PA` + `HAVEN_SIZE` (8 MiB: image, BSS, stage-2 table pool) | memory.h |
| qemu-virt | GICD 0x0800_0000 + 64 KiB, ITS 0x0808_0000 + 128 KiB, GICR 0x080A_0000 + 4 x 128 KiB, SMMUv3 0x0905_0000 + 128 KiB | QEMU's own `info qtree` kept in `20261102-partition-b/runs/K2/readback-v3-max/qmp.json` [F]; sizes added to `qemu-virt/memory.h` |
| cix-p1 | 0x0E01_0000 up to the end of the redistributors (0x0E09_0000 + 0x30_0000) | `CIX_GIC_*` of `cix-p1/memory.h`. The repository records no distributor size and no ITS address, so the whole span from the distributor's base is kept [I]; refusing more is safe |
| cix-p1 | SMMU0 0x0B01_0000 + 128 KiB | base from `cix-p1/memory.h`; size [A]: the two 64 KiB register pages the SMMUv3 architecture defines, marked ASSUMPTION in the header (`CIX_SMMU0_SIZE`) |
| both | HAVEN's console, 4 KiB, unless it is partition A's UART | qemu-virt: UART0 is A's and HAVEN's by default, so only the second PL011 (0x0904_0000, `HAVEN_CONSOLE_UART=1`) is reserved; cix-p1: UART3 (normal build) or UART2 (first light, where A has no UART) |

The CIX values come only from what `src/platform/cix-p1/memory.h` and
`docs/porting/cix-p1-ledger.md` already state; the vendor sources were not
reachable from this machine. Open for the board: the GIC-700's ITS address
and the distributor and SMMU0 sizes from the vendor tree or the board's
ACPI tables.

`stage2.c` includes the platform header by a path relative to itself, so
every build that compiles it (CMake, `scripts/dev/test.sh`,
`scripts/dev/style-check.sh`) finds it without `-I.`.

Three host tests used partition RAM at PA 0x8000_0000, inside HAVEN's image
on qemu-virt; their PAs moved to 0x8800_0000 (`test_core_stubs.c`,
`test_stage2_shared.c`, `test_smmu_hardware.c`). The addresses are
arbitrary in those tests; nothing they check changed.

**Test.** `tests/unit/test_stage2_reserved.c`, built four times
(`test_stage2_reserved`, `_console1`, `_cix`, `_cix_fl`): for each reserved
range written in the test from the platform header (not from stage2.c's
table), a region over the whole range (Normal and Device), over its first
and last page, and one touching its first page is refused and leaves no
state; `add_regions` and a DMA window there are refused; then the
platform's own layout (partition.c's regions for that header, A's UART
included) is admitted.

**Expected.** All four variants fail against the old `stage2.c` (the first
assertion, a region over the image, returns `HV_OK`) and pass with the fix;
the full host suite, `partition-b-check.py` and `qemu-direct-check.sh` still
pass.

**Observed [F].** Old `stage2.c` (from f722c1e) with the new test: qemu-virt
and cix-p1 variants abort at that first assertion. With the fix: all four
pass; host suite 43 of 43 and `scripts/dev/test.sh` pass;
`partition-b-check.py b cortex-a72 60` PASS (qemu-psci);
`qemu-direct-check.sh` PASS (qemu-direct, cortex-a72); every cix-p1 board
variant builds (`tools/board/build-variants.sh`: n2, n3, n8, b2,
first-light).

## H5-4: the denial printed HPFAR_EL2 for permission faults (medium, board evidence)

**What was wrong [F].** `hv_handle_sync()` built the logged IPA from
HPFAR_EL2 for every direct stage-2 abort. For a permission fault without
S1PTW HPFAR_EL2 may be UNKNOWN (the file's own comment, FINDINGS EX1), so
on hardware the denial line and the decoded line could name a wrong IPA.

**Fix.** Two pure helpers in `el2_exceptions.c` (declared in
`el2_exceptions.h`): `hv_s2_hpfar_valid(esr)` (1 unless the fault is a
permission fault without S1PTW) and `hv_s2_par_to_ipa(par, &ipa)`
(PAR_EL1.F clear: PA[51:12]; set: unknown), plus `hv_s2_at_write(esr)`. When
HPFAR is not valid the handler translates FAR_EL2 with AT S1E1W for a
data-abort write (WnR) or AT S1E1R otherwise, through the guest's EL1&0
stage 1 (its registers still hold the guest's values in the trap; KVM's
`__translate_far_to_hpfar()` does the same with S1E1R), saves and restores
the guest's PAR_EL1 around it, and prints `IPA=unknown` in both lines if the
translation fails. The line format is otherwise unchanged, so the existing
checks (`run_shared.py` P0 and P3, `run_hmi.py`) still match; the runners
pull request makes them one anchored line each.

**Test.** `test_s2_fault_ipa_source()` in `tests/unit/test_el2_exceptions.c`:
which fault codes use HPFAR, which AT variant, PAR to IPA with attribute,
SH and RES1 bits dropped, F = 1 as unknown.

**Expected.** The host test passes (it does not compile before: the helpers
are new). On QEMU, whose HPFAR is valid, the translated IPA equals the old
one: `run_shared.py` P0 still logs `IPA=0x71000000 FAR=0x71000100`, now
through AT S1E1W (ESR 0x9385004e: DFSC 0x0E, permission level 2, WnR 1).

**Observed [F].** Host test passes. `run_shared.py <worktree> <out>`: PASS,
all five cases; P0's line `HAVEN: Denied stage-2 violation IPA=0x71000000
FAR=0x71000100 ESR=0x9385004e cpu=0 n=2` and `decoded: write 4 bytes, reg
w5, IPA=0x71000100; ignored`. The board check (an UNKNOWN HPFAR) needs
hardware [A: not exercised here].

## H5-7: rollback left a partly mapped region mapped (low)

**What was wrong [F].** When `hv_arch_stage2_map()` failed in region i, the
rollback loops of `hv_stage2_map_partition()` and `hv_stage2_add_regions()`
unmapped regions k < i only. The arch layer maps page by page, so the first
pages of region i stayed mapped in a partition admission had refused.

**Fix.** Both loops run to k <= i. `s2_unmap_table()` skips unmapped slots,
so unmapping region i's whole extent is safe [F, arch/arm64/mm.c].

**Test.** `tests/unit/test_stage2_rollback.c`: stage2.c built with
`HAVEN_ARCH_ARM64` against a fake arch layer (a page bitmap) that maps half
of the armed region and returns `HV_ENOMEM`; failure in each region of
`map_partition` and each added region of `add_regions` must leave nothing of
the failed call mapped.

**Expected / observed [F].** Against the old stage2.c the test aborts at
the first case (2 pages left mapped); with the fix it passes.

## H5-8: the share rule depended on mapping order (low)

**What was wrong [F].** `check_other_partitions()` counted overlapping
regions. A partition with two read-only windows on one share and a writer in
another partition: reader first, then writer: refused (two overlaps); writer
first: accepted. The audit's harness showed both answers.

**Fix.** The rule counts partitions: every overlap must be an allowed share,
and all of them with one other partition. A second window on the same share
in one partition is one sharer, in both orders; a third partition is still
refused.

**Test.** `test_two_windows_order_independent()` in
`tests/unit/test_stage2_shared.c`: both orders accepted; a third partition
refused in both orders; a writable second window against a writer refused in
both orders.

**Expected / observed [F].** Against the old stage2.c the test aborts at
"reader with two windows first, then the writer" (`HV_EPERM`); with the fix
it passes, and the existing checks of the file still pass.

## Gate

`python3 tools/gate/gate.py pre-push`: PASS (new CRITICAL or MAJOR 0). A
first version of the AT helper took two adjacent `hv_u64` parameters, which
clang-tidy flagged (bugprone-easily-swappable-parameters); it now reads ESR
and FAR from the handler's own context.
