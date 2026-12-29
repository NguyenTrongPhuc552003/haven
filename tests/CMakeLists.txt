# Haven host test suite - unit, integration, isolation, selftests, benchmarks
# Processed by add_subdirectory(tests) from the root CMakeLists.txt (host build only).
# Each target mirrors the exact source set from scripts/dev/test.sh.

# ── Helper: declare a single host test executable and register with CTest ─────
function(haven_test target)
    cmake_parse_arguments(_HT "" "" "SRCS;DEFINES" ${ARGN})

    add_executable(${target} ${_HT_SRCS})
    target_include_directories(${target} PRIVATE ${HAVEN_HOST_INCLUDES})
    target_compile_options(${target}     PRIVATE ${HAVEN_HOST_CFLAGS})

    if(_HT_DEFINES)
        target_compile_definitions(${target} PRIVATE ${_HT_DEFINES})
    endif()

    add_test(NAME ${target} COMMAND ${target})
endfunction()

# ── Shared source aliases (absolute paths, relative to project root) ──────────
set(_S ${CMAKE_SOURCE_DIR}/src)
set(_T ${CMAKE_CURRENT_SOURCE_DIR})

set(CORE_STAGE2    ${_S}/core/mm/stage2.c)
set(CORE_OWNERSHIP ${_S}/core/irq/ownership.c)
set(CORE_BUDGET    ${_S}/core/sched/budget.c)
set(CORE_SMMU      ${_S}/core/dma/smmu.c)
set(CORE_IOMMU     ${_S}/core/iommu/iommu_policy.c)
set(CORE_TIMER     ${_S}/core/time/timer.c)
set(CORE_EL2       ${_S}/core/exc/el2_exceptions.c)

set(GUEST_UART     ${_S}/guest/drivers/uart.c)
set(GUEST_RTOS     ${_S}/guest/rtos/freertos_integration.c)

set(PRINTK_STUB    ${_T}/common/printk_stub.c)

# ── Unit tests ────────────────────────────────────────────────────────────────
haven_test(test_core_stubs
    SRCS ${_T}/unit/test_core_stubs.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
)
haven_test(test_smmu_dma
    SRCS ${_T}/unit/test_smmu_dma.c
         ${CORE_STAGE2} ${CORE_SMMU}
)
haven_test(test_stage2_attrs
    SRCS ${_T}/unit/test_stage2_attrs.c
         ${CORE_STAGE2}
)
haven_test(test_stage2_shared
    SRCS ${_T}/unit/test_stage2_shared.c
         ${CORE_STAGE2}
)
# HAVEN's own memory and MMIO kept from partitions, per platform and
# console (docs/methodology/stage2/20261229-a5-haven, H5-3)
haven_test(test_stage2_reserved
    SRCS ${_T}/unit/test_stage2_reserved.c ${CORE_STAGE2}
)
haven_test(test_stage2_reserved_console1
    SRCS ${_T}/unit/test_stage2_reserved.c ${CORE_STAGE2}
    DEFINES HAVEN_CONSOLE_UART=1
)
haven_test(test_stage2_reserved_cix
    SRCS ${_T}/unit/test_stage2_reserved.c ${CORE_STAGE2}
    DEFINES HAVEN_PLATFORM_CIX_P1
)
haven_test(test_stage2_reserved_cix_fl
    SRCS ${_T}/unit/test_stage2_reserved.c ${CORE_STAGE2}
    DEFINES HAVEN_PLATFORM_CIX_P1 HAVEN_CIX_FIRST_LIGHT
)
# Rollback of a partly mapped region, against a fake arch layer (H5-7)
haven_test(test_stage2_rollback
    SRCS ${_T}/unit/test_stage2_rollback.c ${CORE_STAGE2}
    DEFINES HAVEN_ARCH_ARM64
)
haven_test(test_smmu_ste
    SRCS ${_T}/unit/test_smmu_ste.c
)
haven_test(test_el2_exceptions
    SRCS ${_T}/unit/test_el2_exceptions.c
         ${CORE_EL2}
)
haven_test(test_gicr_frames
    SRCS ${_T}/unit/test_gicr_frames.c
         ${_S}/core/irq/gicr_frames.c
)
# List-register decisions (docs/methodology/stage2/20261124-lr-overflow)
haven_test(test_lr
    SRCS ${_T}/unit/test_lr.c
         ${_S}/core/irq/lr.c
)
haven_test(test_vgic
    SRCS ${_T}/unit/test_vgic.c
         ${_S}/core/irq/vgic.c
)
# The same model at the cix-p1 width (docs/methodology/stage2/20261109-cix-p1-platform)
haven_test(test_vgic_wide
    SRCS ${_T}/unit/test_vgic_wide.c
         ${_S}/core/irq/vgic.c
    DEFINES HAVEN_VGIC_NR_IRQS=352U
)
# partitions_launch() per platform layout (docs/methodology/stage2/20261109-d5-platform-layout)
haven_test(test_partition_layout
    SRCS ${_T}/unit/test_partition_layout.c
         ${_S}/core/partition.c
)
haven_test(test_partition_layout_cix
    SRCS ${_T}/unit/test_partition_layout.c
         ${_S}/core/partition.c
    DEFINES HAVEN_PLATFORM_CIX_P1 HAVEN_PART_A_DTB_IPA=0x110000000
)
# ... with 8 vCPUs (docs/methodology/stage2/20261112-multi-vcpu-n)
haven_test(test_partition_layout_cix8
    SRCS ${_T}/unit/test_partition_layout.c
         ${_S}/core/partition.c
    DEFINES HAVEN_PLATFORM_CIX_P1 HAVEN_PART_A_DTB_IPA=0x110000000
            HAVEN_PART_A_VCPUS=8
)
# haven-boot.efi's tables per platform (docs/methodology/stage2/
# 20261124-loader-cix-p1, row L3)
haven_test(test_boot_layout SRCS ${_T}/unit/test_boot_layout.c)
target_include_directories(test_boot_layout PRIVATE
    ${CMAKE_SOURCE_DIR}/boot/efi ${_S}/platform/qemu-virt)
haven_test(test_boot_layout_cix SRCS ${_T}/unit/test_boot_layout.c
    DEFINES HAVEN_PLATFORM_CIX_P1)
target_include_directories(test_boot_layout_cix PRIVATE
    ${CMAKE_SOURCE_DIR}/boot/efi ${_S}/platform/cix-p1)
haven_test(test_sysreg_trap
    SRCS ${_T}/unit/test_sysreg_trap.c
         ${_S}/core/exc/sysreg_trap.c
         ${_S}/core/exc/mmio.c
         ${_S}/core/irq/vgic.c
)
haven_test(test_mmio
    SRCS ${_T}/unit/test_mmio.c
         ${_S}/core/exc/mmio.c
)
haven_test(test_boot_protocol
    SRCS ${_T}/unit/test_boot_protocol.c
         ${_S}/core/boot_protocol.c
)
haven_test(test_psci
    SRCS ${_T}/unit/test_psci.c
         ${_S}/core/exc/psci.c
)
haven_test(test_timer
    SRCS ${_T}/unit/test_timer.c
         ${CORE_TIMER}
)
haven_test(test_iommu_policy
    SRCS ${_T}/unit/test_iommu_policy.c
         ${CORE_IOMMU}
)
haven_test(test_guest_uart
    SRCS ${_T}/unit/test_guest_uart.c
         ${GUEST_UART}
)
haven_test(test_freertos_integration
    SRCS ${_T}/unit/test_freertos_integration.c ${PRINTK_STUB}
         ${GUEST_RTOS}
)

# ── Integration tests ─────────────────────────────────────────────────────────
haven_test(test_isolation_flow
    SRCS ${_T}/integration/test_isolation_flow.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
         ${CORE_SMMU} ${CORE_TIMER} ${CORE_IOMMU} ${CORE_EL2}
)
haven_test(test_isolation_negative
    SRCS ${_T}/integration/test_isolation_negative.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
         ${CORE_SMMU} ${CORE_TIMER} ${CORE_IOMMU} ${CORE_EL2}
)
haven_test(test_fault_injection
    SRCS ${_T}/integration/test_fault_injection.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
         ${CORE_SMMU} ${CORE_TIMER} ${CORE_IOMMU} ${CORE_EL2}
)
haven_test(test_secondary_cpu_isolation
    SRCS ${_T}/integration/test_secondary_cpu_isolation.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
)
haven_test(test_smmu_hardware
    SRCS ${_T}/integration/test_smmu_hardware.c
         ${CORE_STAGE2} ${CORE_SMMU} ${CORE_IOMMU}
)

# ── Isolation tests ───────────────────────────────────────────────────────────
haven_test(test_spatial_isolation
    SRCS ${_T}/isolation/test_spatial_isolation.c
         ${CORE_STAGE2} ${CORE_SMMU} ${CORE_IOMMU}
)
haven_test(test_temporal_isolation
    SRCS ${_T}/isolation/test_temporal_isolation.c ${PRINTK_STUB}
         ${CORE_BUDGET} ${CORE_OWNERSHIP} ${CORE_TIMER}
)

# ── Selftests ─────────────────────────────────────────────────────────────────
haven_test(test_hypervisor_invariants
    SRCS ${_T}/selftests/test_hypervisor_invariants.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
         ${CORE_IOMMU} ${CORE_SMMU} ${CORE_EL2} ${CORE_TIMER}
)

# ── Fuzzing the guest-facing EL2 code (docs/methodology/stage2/20261225-el2-fuzz)
set(FUZZ_EL2_SRCS
    ${_T}/fuzz/fuzz_el2.c
    ${_S}/core/exc/mmio.c
    ${_S}/core/irq/vgic.c
    ${_S}/core/exc/psci.c
    ${_S}/core/exc/sysreg_trap.c
)
# every pull request: a fixed-seed series of inputs, at both model widths
haven_test(fuzz_el2_replay
    SRCS ${FUZZ_EL2_SRCS}
    DEFINES HAVEN_FUZZ_STANDALONE
)
haven_test(fuzz_el2_replay_cix
    SRCS ${FUZZ_EL2_SRCS}
    DEFINES HAVEN_FUZZ_STANDALONE HAVEN_VGIC_NR_IRQS=352U HAVEN_PSCI_MAX_VCPUS=8U HAVEN_MMIO_MAX_REGIONS=72U
)
# libFuzzer (clang only): the quality gate's deep tier builds and runs it
option(HAVEN_FUZZ "Build the libFuzzer target for the EL2 code (clang)" OFF)
if(HAVEN_FUZZ)
    set(_HAVEN_FUZZ_SAN -fsanitize=fuzzer,address,undefined -fno-sanitize-recover=undefined -fno-omit-frame-pointer)
    add_executable(fuzz_el2 ${FUZZ_EL2_SRCS})
    target_include_directories(fuzz_el2 PRIVATE ${HAVEN_HOST_INCLUDES})
    target_compile_options(fuzz_el2 PRIVATE ${HAVEN_HOST_CFLAGS} -g ${_HAVEN_FUZZ_SAN})
    target_link_options(fuzz_el2 PRIVATE ${_HAVEN_FUZZ_SAN})
endif()

# ── Demo programs ─────────────────────────────────────────────────────────────
haven_test(demo_two_partition
    SRCS ${_T}/demos/demo_two_partition.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
         ${CORE_SMMU} ${CORE_TIMER} ${CORE_IOMMU} ${CORE_EL2}
)

# ── Benchmarks ────────────────────────────────────────────────────────────────
haven_test(bench_isolation_latency
    SRCS ${_T}/benchmarks/bench_isolation_latency.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
         ${CORE_SMMU} ${CORE_TIMER} ${CORE_IOMMU}
    DEFINES ${HAVEN_BENCH_DEFINES}
)
haven_test(bench_temporal_isolation
    SRCS ${_T}/benchmarks/bench_temporal_isolation.c ${PRINTK_STUB}
         ${CORE_BUDGET} ${CORE_TIMER}
    DEFINES ${HAVEN_BENCH_DEFINES}
)
haven_test(bench_stage2_fault
    SRCS ${_T}/benchmarks/bench_stage2_fault.c ${PRINTK_STUB}
         ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
    DEFINES ${HAVEN_BENCH_DEFINES}
)
haven_test(bench_smmu_policy
    SRCS ${_T}/benchmarks/bench_smmu_policy.c ${PRINTK_STUB}
         ${CORE_SMMU} ${CORE_STAGE2} ${CORE_OWNERSHIP} ${CORE_BUDGET}
    DEFINES ${HAVEN_BENCH_DEFINES}
)
