cmake_minimum_required(VERSION 3.22)
# The version's one copy is VERSION (20261219-build-identity, HT-07)
file(STRINGS "${CMAKE_CURRENT_SOURCE_DIR}/VERSION" HAVEN_VERSION_FILE LIMIT_COUNT 1)
# a VERSION change configures again, so the banner follows it (R2-H4)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/VERSION")
project(haven VERSION ${HAVEN_VERSION_FILE} LANGUAGES C ASM)

# ─────────────────────────────────────────────────────────────────────────────
# Haven - Static Partition Hypervisor
# Primary build system: CMake (replaces all Makefiles).
#
# Quick-start:
#   cmake --preset arm64-qemu && cmake --build build   # ARM64 QEMU target
#   cmake --preset host-tests  && cmake --build build-host && ctest --test-dir build-host
#
# See CMakePresets.json for all available presets.
# ─────────────────────────────────────────────────────────────────────────────

include(cmake/flags.cmake)
# SOURCE_DATE_EPOCH for every compile: the HEAD commit time unless the
# environment sets it (byte-identical images for one commit)
include(cmake/reproducible.cmake)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# ── Build options ─────────────────────────────────────────────────────────────
option(HAVEN_ARCH_ARM64  "Build for ARM64 bare-metal"    OFF)
option(HAVEN_HOST_BUILD  "Build for host (unit tests)"   OFF)
set(PLATFORM "qemu-virt" CACHE STRING
    "Target platform: qemu-virt | cix-p1 (draft, compile-only) | imx95-devkit | imx8qm-mek")

# Derive preprocessor platform symbol, e.g. imx95-devkit → HAVEN_PLATFORM_IMX95_DEVKIT
string(TOUPPER  "${PLATFORM}" _plat_upper)
string(REPLACE  "-" "_" _plat_sym "${_plat_upper}")
set(HAVEN_PLATFORM_DEFINE "HAVEN_PLATFORM_${_plat_sym}")

# PSCI boot profile (FINDINGS B1, owner decision E2, 2026-10-31).
# Only qemu-virt has profiles; cix-p1 uses SMC (below); the legacy i.MX
# platforms keep the historical HVC conduit, which is unverified for them.
#   qemu-direct : QEMU loads HAVEN directly at EL2. No PSCI provider exists, so
#                 CPU_ON is declared unavailable and no HVC/SMC is executed.
#   qemu-tfa    : TF-A BL1/BL2/BL31 provides PSCI at EL3; CPU_ON uses SMC.
#   qemu-psci   : QEMU loads HAVEN directly at EL2 and answers PSCI itself.
#                 With virtualization=on, secure=off and no firmware, the virt
#                 machine selects the SMC conduit for its built-in PSCI
#                 emulation (QEMU hw/arm/virt.c), so CPU_ON uses SMC and
#                 partition B starts on CPU 2 (owner approval 2026-11-02).
set(HAVEN_BOOT_PROFILE "qemu-direct" CACHE STRING
    "qemu-virt PSCI boot profile: qemu-direct | qemu-tfa | qemu-psci")
set_property(CACHE HAVEN_BOOT_PROFILE PROPERTY STRINGS qemu-direct qemu-tfa qemu-psci)
if(PLATFORM STREQUAL "qemu-virt")
    if(HAVEN_BOOT_PROFILE STREQUAL "qemu-direct")
        set(HAVEN_PSCI_CONDUIT_DEFINE HAVEN_PSCI_CONDUIT_NONE)
    elseif(HAVEN_BOOT_PROFILE STREQUAL "qemu-tfa" OR
           HAVEN_BOOT_PROFILE STREQUAL "qemu-psci")
        set(HAVEN_PSCI_CONDUIT_DEFINE HAVEN_PSCI_CONDUIT_SMC)
    else()
        message(FATAL_ERROR
            "Unknown HAVEN_BOOT_PROFILE '${HAVEN_BOOT_PROFILE}' "
            "(expected qemu-direct, qemu-tfa or qemu-psci)")
    endif()
elseif(PLATFORM STREQUAL "cix-p1")
    # CIX P1: TF-A at EL3 provides PSCI over SMC (Linux v7.3 sky1.dtsi,
    # /psci method "smc"); partitions keep PSCI over HVC, emulated by HAVEN.
    set(HAVEN_PSCI_CONDUIT_DEFINE HAVEN_PSCI_CONDUIT_SMC)
else()
    set(HAVEN_PSCI_CONDUIT_DEFINE HAVEN_PSCI_CONDUIT_HVC)
endif()

# ── Include paths ─────────────────────────────────────────────────────────────
set(HAVEN_ARM64_INCLUDES
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_SOURCE_DIR}/arch/arm64/include
    ${CMAKE_SOURCE_DIR}
)
set(HAVEN_HOST_INCLUDES
    ${CMAKE_SOURCE_DIR}/include
    ${CMAKE_SOURCE_DIR}
)

# ── Core sources (portable - compiled for both ARM64 and host builds) ─────────
set(HAVEN_CORE_SRCS
    src/core/mm/stage2.c
    src/core/irq/ownership.c
    src/core/irq/vgic.c
    src/core/irq/gicr_frames.c
    src/core/irq/lr.c
    src/core/sched/budget.c
    src/core/dma/smmu.c
    src/core/iommu/iommu_policy.c
    src/core/time/timer.c
    src/core/exc/el2_exceptions.c
    src/core/exc/psci.c
    src/core/boot_protocol.c
    src/core/exc/mmio.c
    src/core/exc/sysreg_trap.c
    src/core/partition.c
    src/core/init.c
)
set(HAVEN_COMMON_SRCS
    src/common/printk.c
    src/common/string.c
    src/common/panic.c
    src/common/spinlock.c
)
set(HAVEN_GUEST_SRCS
    src/guest/drivers/uart.c
    src/guest/rtos/freertos_integration.c
)

# ═════════════════════════════════════════════════════════════════════════════
# ARM64 cross-compile path
# Produces: haven.elf, haven.bin, guest_a.elf, guest_a.bin, guest_b.elf, guest_b.bin
# ═════════════════════════════════════════════════════════════════════════════
if(HAVEN_ARCH_ARM64)

    # ── Architecture sources ──────────────────────────────────────────────────
    set(HAVEN_ARCH_C_SRCS
        arch/arm64/cpu.c
        arch/arm64/mm.c
        arch/arm64/timer.c
        arch/arm64/irq.c
        arch/arm64/smp.c
        arch/arm64/mmu_el2.c
        arch/arm64/budget_hw.c
    )
    set(HAVEN_ARCH_ASM_SRCS
        arch/arm64/entry.S
        arch/arm64/context.S
        arch/arm64/boot.S
        arch/arm64/partition.S
    )

    # ── Hardware driver sources ───────────────────────────────────────────────
    # UART is platform-specific to avoid duplicate uart_putchar/uart_init symbols.
    set(HAVEN_DRIVER_SRCS
        drivers/irqchip/gic_v3.c
        drivers/iommu/smmu_v3.c
        drivers/pci/ecam.c
    )
    if(PLATFORM STREQUAL "imx95-devkit")
        list(APPEND HAVEN_DRIVER_SRCS drivers/uart/imx_uart.c)
    else()
        list(APPEND HAVEN_DRIVER_SRCS drivers/uart/pl011.c)
    endif()

    # ── Platform sources ──────────────────────────────────────────────────────
    set(HAVEN_PLATFORM_SRCS src/platform/${PLATFORM}/platform.c)

    # ── Set ARM64 assembler flags per .S source file ──────────────────────────
    foreach(_asm IN LISTS HAVEN_ARCH_ASM_SRCS)
        set_source_files_properties(${_asm} PROPERTIES
            COMPILE_FLAGS
            "${HAVEN_ARM64_ASFLAGS} -Iarch/arm64/include -Iinclude"
        )
    endforeach()

    # ── haven executable ──────────────────────────────────────────────────────
    add_executable(haven
        ${HAVEN_ARCH_C_SRCS}
        ${HAVEN_ARCH_ASM_SRCS}
        ${HAVEN_DRIVER_SRCS}
        ${HAVEN_CORE_SRCS}
        ${HAVEN_COMMON_SRCS}
        ${HAVEN_PLATFORM_SRCS}
        ${HAVEN_GUEST_SRCS}
    )
    target_include_directories(haven PRIVATE ${HAVEN_ARM64_INCLUDES})
    target_compile_options(haven    PRIVATE ${HAVEN_ARM64_CFLAGS})
    target_compile_definitions(haven PRIVATE
        HAVEN_ARCH_ARM64
        ${HAVEN_PLATFORM_DEFINE}
        ${HAVEN_PSCI_CONDUIT_DEFINE}
    )
    # The evaluation campaign's grant 2 (docs/methodology/stage2/
    # 20261119-evaluation-campaign/s3/): a second DMA device for partition A
    # and one SPI for partition B, qemu-virt only. Off: the image is unchanged.
    option(HAVEN_CAMPAIGN_GRANT2 "qemu-virt: scenario 3's second grant (campaign only)" OFF)
    if(HAVEN_CAMPAIGN_GRANT2)
        target_compile_definitions(haven PRIVATE HAVEN_CAMPAIGN_GRANT2)
    endif()
    # Linux in partition A (docs/methodology/stage2/20261104-linux-partition):
    # partition A gets the device tree's IPA in x0 instead of the demo
    # guest's DMA grant bits. 0 = demo guest.
    set(HAVEN_PART_A_DTB_IPA 0 CACHE STRING "Partition A device tree IPA for a Linux guest (0: demo guest)")
    if(NOT HAVEN_PART_A_DTB_IPA STREQUAL "0")
        target_compile_definitions(haven PRIVATE HAVEN_PART_A_DTB_IPA=${HAVEN_PART_A_DTB_IPA})
    endif()
    # HAVEN's own console in QEMU (docs/methodology/stage2/20261109-qemu-console):
    # 0 = PL011 UART0, shared with partition A; 1 = QEMU virt's second
    # Normal-world PL011 (0x09040000; QEMU needs a second -serial).
    set(HAVEN_CONSOLE_UART 0 CACHE STRING "QEMU virt: HAVEN console, 0 = UART0, 1 = second PL011")
    if(NOT HAVEN_CONSOLE_UART STREQUAL "0")
        target_compile_definitions(haven PRIVATE HAVEN_CONSOLE_UART=${HAVEN_CONSOLE_UART})
    endif()
    # Partition A with more than one vCPU (docs/architecture/multi-vcpu.md):
    # vCPU i runs on the platform's PART_A_CPU(i): at most 3 on qemu-virt
    # (CPU 2 is partition B's), 8 on cix-p1. Linux only.
    # Test aids for the LR overflow path (docs/methodology/stage2/
    # 20261124-lr-overflow): use at most HAVEN_TEST_LRS list registers;
    # send every HAVEN_TEST_LR_FULL-th hardware interrupt through the
    # overflow path. 0 (the default) leaves the build as it is.
    set(HAVEN_TEST_LRS 0 CACHE STRING "Test aid: use at most this many list registers (0: all)")
    set(HAVEN_TEST_LR_FULL 0 CACHE STRING "Test aid: every N-th hardware interrupt waits (0: none)")
    if(NOT HAVEN_TEST_LRS STREQUAL "0")
        target_compile_definitions(haven PRIVATE HAVEN_TEST_LRS=${HAVEN_TEST_LRS}U)
    endif()
    if(NOT HAVEN_TEST_LR_FULL STREQUAL "0")
        target_compile_definitions(haven PRIVATE HAVEN_TEST_LR_FULL=${HAVEN_TEST_LR_FULL}U)
    endif()
    set(HAVEN_PART_A_VCPUS 1 CACHE STRING "vCPUs of partition A (1 to the platform's maximum; more than 1 needs HAVEN_PART_A_DTB_IPA)")
    if(NOT HAVEN_PART_A_VCPUS STREQUAL "1")
        if(HAVEN_PART_A_DTB_IPA STREQUAL "0")
            message(FATAL_ERROR "HAVEN_PART_A_VCPUS > 1 needs a Linux guest (HAVEN_PART_A_DTB_IPA)")
        endif()
        target_compile_definitions(haven PRIVATE HAVEN_PART_A_VCPUS=${HAVEN_PART_A_VCPUS})
    endif()
    # HAVEN_PART_B_BUDGET_OFF: partition B is not throttled (no 2 ms per 10 ms
    # budget on its CPUs); docs/methodology/stage2/20261227-crash-containment.
    option(HAVEN_PART_B_BUDGET_OFF "Partition B runs without a CPU time budget" OFF)
    if(HAVEN_PART_B_BUDGET_OFF)
        target_compile_definitions(haven PRIVATE HAVEN_PART_B_BUDGET_OFF)
    endif()
    # HAVEN_GUEST_B_CLUSTER: see guest_b below.
    option(HAVEN_GUEST_B_CLUSTER "Partition B runs the 1 kHz cluster loop after its tests" OFF)
    # HAVEN_GUEST_B_GPIO: QEMU virt's PL061 granted to partition B, which drives
    # its period and heartbeat pins from the cluster loop (cockpit-demo.md W3).
    option(HAVEN_GUEST_B_GPIO "Partition B owns the PL061 GPIO (qemu-virt)" OFF)
    if(HAVEN_GUEST_B_GPIO)
        if(NOT PLATFORM STREQUAL "qemu-virt" OR NOT HAVEN_GUEST_B_CLUSTER)
            message(FATAL_ERROR "HAVEN_GUEST_B_GPIO needs PLATFORM qemu-virt and HAVEN_GUEST_B_CLUSTER=ON")
        endif()
        target_compile_definitions(haven PRIVATE HAVEN_GUEST_B_GPIO)
    endif()
    # HAVEN_SHARED_PAGE: the cluster's single-writer shared page, B writes and
    # A reads (docs/architecture/cockpit-demo.md W2b); qemu-virt only, and B
    # publishes from its cluster loop, so it needs HAVEN_GUEST_B_CLUSTER.
    option(HAVEN_SHARED_PAGE "Shared page written by partition B, read by partition A" OFF)
    if(HAVEN_SHARED_PAGE)
        if(NOT PLATFORM STREQUAL "qemu-virt" OR NOT HAVEN_GUEST_B_CLUSTER)
            message(FATAL_ERROR "HAVEN_SHARED_PAGE needs PLATFORM qemu-virt and HAVEN_GUEST_B_CLUSTER=ON")
        endif()
        target_compile_definitions(haven PRIVATE HAVEN_SHARED_PAGE)
        # Negative control only: partition A also writable, which admission
        # must refuse (docs/methodology/stage2/20261227-shared-page, case P1).
        option(HAVEN_SHARED_PAGE_A_RW "Negative control: partition A may write the shared page" OFF)
        if(HAVEN_SHARED_PAGE_A_RW)
            target_compile_definitions(haven PRIVATE HAVEN_SHARED_PAGE_A_RW)
        endif()
    endif()
    # Partition B's vCPUs (design B1 of 20261128-partition-b-vcpus), one per
    # CPU from PART_B_CPU; the guest gets a status record and a stack each.
    set(HAVEN_PART_B_VCPUS 1 CACHE STRING "vCPUs of partition B (1 to the platform's PART_B_MAX_VCPUS)")
    if(NOT HAVEN_PART_B_VCPUS STREQUAL "1")
        target_compile_definitions(haven PRIVATE HAVEN_PART_B_VCPUS=${HAVEN_PART_B_VCPUS})
    endif()
    # Interrupt IDs of the emulated GIC (include/haven/vgic.h): 64 unless the
    # platform needs more. cix-p1: 352 (ITLinesNumber 10) covers its granted
    # SPIs, UART2 = 330 and UART3 = 331
    # (docs/methodology/stage2/20261109-cix-p1-platform).
    if(PLATFORM STREQUAL "cix-p1")
        target_compile_definitions(haven PRIVATE HAVEN_VGIC_NR_IRQS=352U)
        # First-light build (20261217-board-kit K2): HAVEN's console on
        # UART2 (the J135 debug header), partition A without a UART
        option(HAVEN_CIX_FIRST_LIGHT "cix-p1: HAVEN's console on UART2, partition A without a UART" OFF)
        if(HAVEN_CIX_FIRST_LIGHT)
            target_compile_definitions(haven PRIVATE HAVEN_CIX_FIRST_LIGHT)
        endif()
        # Link address 0xF0000000 (owner decision 2026-11-09,
        # docs/porting/cix-p1-loading.md), as HAVEN_LOAD_PA in its memory.h
        target_link_options(haven PRIVATE -Wl,--defsym=HV_LOAD_ADDR=0xF0000000)
        # Up to 8 vCPUs for partition A: the PSCI vCPU table and 8 x (1 + 8)
        # emulated regions (docs/methodology/stage2/20261112-multi-vcpu-n)
        target_compile_definitions(haven PRIVATE HAVEN_PSCI_MAX_VCPUS=8U
                                                 HAVEN_MMIO_MAX_REGIONS=72U)
    elseif(HAVEN_PART_A_VCPUS GREATER 2)
        math(EXPR _haven_mmio "${HAVEN_PART_A_VCPUS} * (${HAVEN_PART_A_VCPUS} + 1)")
        target_compile_definitions(haven PRIVATE HAVEN_MMIO_MAX_REGIONS=${_haven_mmio}U)
    endif()
    # What the banner says about this build (20261219-build-identity,
    # HT-07): the version, HEAD's commit when CMake configured (it configures
    # again when HEAD moves, cmake/reproducible.cmake) and the options that
    # change the image's layout.
    set(_haven_commit "unknown")
    find_program(HAVEN_GIT_EXECUTABLE git)
    # A tree exported with git archive has no .git: the exporter says which
    # commit it is (scripts/release/make-try-bundle.sh), as it does for
    # SOURCE_DATE_EPOCH, so the image equals a checkout build's
    if(DEFINED ENV{HAVEN_BUILD_COMMIT})
        if(NOT "$ENV{HAVEN_BUILD_COMMIT}" MATCHES "^[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]+$")
            message(FATAL_ERROR "HAVEN_BUILD_COMMIT='$ENV{HAVEN_BUILD_COMMIT}' is not a hexadecimal commit")
        endif()
        string(SUBSTRING "$ENV{HAVEN_BUILD_COMMIT}" 0 12 _haven_commit)
    elseif(HAVEN_GIT_EXECUTABLE)
        execute_process(COMMAND ${HAVEN_GIT_EXECUTABLE} rev-parse --short=12 HEAD
                        WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
                        OUTPUT_VARIABLE _haven_head OUTPUT_STRIP_TRAILING_WHITESPACE
                        RESULT_VARIABLE _haven_head_rc ERROR_QUIET)
        if(_haven_head_rc EQUAL 0 AND _haven_head MATCHES "^[0-9a-f]+$")
            set(_haven_commit "${_haven_head}")
            # tracked changes at configure time are marked; a commit or
            # checkout configures again through the ref log (R2-H4,
            # 20261220-r2-build-ci)
            execute_process(COMMAND ${HAVEN_GIT_EXECUTABLE} diff --quiet HEAD --
                            WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
                            RESULT_VARIABLE _haven_dirty_rc ERROR_QUIET)
            if(_haven_dirty_rc EQUAL 1)
                string(APPEND _haven_commit "-dirty")
            endif()
            execute_process(COMMAND ${HAVEN_GIT_EXECUTABLE} rev-parse --absolute-git-dir
                            WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
                            OUTPUT_VARIABLE _haven_commit_git_dir
                            OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
            if(_haven_commit_git_dir AND EXISTS "${_haven_commit_git_dir}/logs/HEAD")
                set_property(DIRECTORY APPEND PROPERTY
                    CMAKE_CONFIGURE_DEPENDS "${_haven_commit_git_dir}/logs/HEAD")
            endif()
        endif()
    endif()
    if(PLATFORM STREQUAL "cix-p1" AND HAVEN_CIX_FIRST_LIGHT)
        set(_haven_fl "on")
    else()
        set(_haven_fl "off")
    endif()
    set(_haven_options "platform ${PLATFORM}, profile ${HAVEN_BOOT_PROFILE}, partition A vCPUs ${HAVEN_PART_A_VCPUS}, partition B vCPUs ${HAVEN_PART_B_VCPUS}, first light ${_haven_fl}")
    target_compile_definitions(haven PRIVATE
        "HAVEN_VERSION_STRING=\"${PROJECT_VERSION}\""
        "HAVEN_BUILD_COMMIT=\"${_haven_commit}\""
        "HAVEN_BUILD_OPTIONS=\"${_haven_options}\"")
    message(STATUS "Haven build: ${PROJECT_VERSION}, commit ${_haven_commit}; ${_haven_options}")
    message(STATUS "Haven PSCI conduit: ${HAVEN_PSCI_CONDUIT_DEFINE}"
                   " (profile ${HAVEN_BOOT_PROFILE})")
    target_link_options(haven PRIVATE
        -T ${CMAKE_SOURCE_DIR}/linker.ld
        ${HAVEN_ARM64_LDFLAGS}
    )
    set_target_properties(haven PROPERTIES
        OUTPUT_NAME "haven"
        SUFFIX      ".elf"
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}
    )

    # Print section sizes after every link
    if(CMAKE_SIZE)
        add_custom_command(TARGET haven POST_BUILD
            COMMAND ${CMAKE_SIZE} $<TARGET_FILE:haven>
            COMMENT "haven.elf section sizes"
        )
    endif()

    # haven.bin - raw binary for flashing / QEMU -kernel
    add_custom_command(TARGET haven POST_BUILD
        COMMAND ${CMAKE_OBJCOPY} -O binary
                $<TARGET_FILE:haven>
                ${CMAKE_BINARY_DIR}/haven.bin
        COMMENT "objcopy → haven.bin"
    )

    # ── Guest A - bare-metal EL1 stub at PA 0x80800000 ───────────────────────
    set_source_files_properties(tests/demos/guest_a_entry.S
        tests/demos/guest_vectors.S PROPERTIES
        COMPILE_FLAGS
        "${HAVEN_ARM64_ASFLAGS} -Iarch/arm64/include -Iinclude"
    )
    add_executable(guest_a tests/demos/guest_a_entry.S tests/demos/guest_vectors.S
        tests/demos/guest_a_dma.c tests/demos/guest_a_irq.c tests/demos/guest_a_duty.c
        tests/demos/guest_mmu.c)
    target_include_directories(guest_a PRIVATE
        ${CMAKE_SOURCE_DIR}/arch/arm64/include
        ${CMAKE_SOURCE_DIR}/include
    )
    # Stage-1 MMU off at EL1: all accesses are Device memory, so no
    # unaligned accesses may be generated.
    set_source_files_properties(tests/demos/guest_a_dma.c tests/demos/guest_a_irq.c
        tests/demos/guest_a_duty.c tests/demos/guest_a_shared.c tests/demos/guest_b_timer.c
        tests/demos/guest_b_cluster.c tests/demos/guest_mmu.c PROPERTIES
        COMPILE_OPTIONS "${HAVEN_ARM64_CFLAGS};-mstrict-align;-O2"
    )
    # Interference aggressor in partition A: 0 none, 1 CPU loop, 2 memory
    # stream (docs/methodology/stage2/20261102-interference/PLAN.md).
    set(HAVEN_DEMO_A_LOAD 0 CACHE STRING "Partition A load: 0 none, 1 cpu, 2 memory")
    target_compile_definitions(guest_a PRIVATE GUEST_A_LOAD=${HAVEN_DEMO_A_LOAD})
    target_link_options(guest_a PRIVATE
        -T ${CMAKE_SOURCE_DIR}/linker-guest.ld
        -nostdlib -static
    )
    set_target_properties(guest_a PROPERTIES
        OUTPUT_NAME "guest_a"
        SUFFIX      ".elf"
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}
    )
    add_custom_command(TARGET guest_a POST_BUILD
        COMMAND ${CMAKE_OBJCOPY} -O binary
                $<TARGET_FILE:guest_a>
                ${CMAKE_BINARY_DIR}/guest_a.bin
        COMMENT "objcopy → guest_a.bin"
    )

    # ── Guest B - RTOS-class EL1 stub at PA 0xA0800000 ───────────────────────
    set_source_files_properties(tests/demos/guest_b_entry.S PROPERTIES
        COMPILE_FLAGS
        "${HAVEN_ARM64_ASFLAGS} -Iarch/arm64/include -Iinclude"
    )
    # HAVEN_GUEST_B_CLUSTER: partition B ends in a 1 kHz loop that never stops
    # (tests/demos/guest_b_cluster.c, docs/methodology/stage2/
    # 20261227-crash-containment); off, B halts after its tests as before.
    add_executable(guest_b tests/demos/guest_b_entry.S tests/demos/guest_vectors.S
        tests/demos/guest_b_timer.c tests/demos/guest_mmu.c)
    if(HAVEN_GUEST_B_CLUSTER)
        target_sources(guest_b PRIVATE tests/demos/guest_b_cluster.c)
        target_compile_definitions(guest_b PRIVATE GUEST_B_CLUSTER)
    endif()
    if(HAVEN_GUEST_B_GPIO)
        target_compile_definitions(guest_b PRIVATE GUEST_B_GPIO)
        if(HAVEN_SHARED_PAGE) # A pokes B's GPIO after its shared-page test
            target_compile_definitions(guest_a PRIVATE GUEST_A_GPIO_POKE)
        endif()
    endif()
    if(HAVEN_SHARED_PAGE)
        target_sources(guest_a PRIVATE tests/demos/guest_a_shared.c)
        target_compile_definitions(guest_a PRIVATE GUEST_SHARED_PAGE)
        target_compile_definitions(guest_b PRIVATE GUEST_SHARED_PAGE)
        # Board option: B cleans the record's cache line after each update,
        # for a reader with a non-cacheable mapping (Linux /dev/mem,
        # docs/methodology/stage2/20261229-linux-hmi). Off by default.
        option(HAVEN_SHARED_PAGE_CLEAN "Partition B cleans the shared record to PoC after each update" OFF)
        if(HAVEN_SHARED_PAGE_CLEAN)
            target_compile_definitions(guest_b PRIVATE GUEST_SHARED_CLEAN)
        endif()
    endif()
    target_include_directories(guest_b PRIVATE
        ${CMAKE_SOURCE_DIR}/arch/arm64/include
        ${CMAKE_SOURCE_DIR}/include
    )
    if(NOT HAVEN_PART_B_VCPUS STREQUAL "1")
        target_compile_definitions(guest_b PRIVATE GUEST_B_VCPUS=${HAVEN_PART_B_VCPUS})
    endif()
    target_link_options(guest_b PRIVATE
        -T ${CMAKE_SOURCE_DIR}/linker-guest-b.ld
        -nostdlib -static
    )
    set_target_properties(guest_b PROPERTIES
        OUTPUT_NAME "guest_b"
        SUFFIX      ".elf"
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}
    )
    add_custom_command(TARGET guest_b POST_BUILD
        COMMAND ${CMAKE_OBJCOPY} -O binary
                $<TARGET_FILE:guest_b>
                ${CMAKE_BINARY_DIR}/guest_b.bin
        COMMENT "objcopy → guest_b.bin"
    )

    # ── ARM64 helper targets ──────────────────────────────────────────────────
    add_custom_target(qemu-run
        DEPENDS haven guest_a guest_b
        COMMAND chmod +x ${CMAKE_SOURCE_DIR}/scripts/qemu/qemu-run.sh
        COMMAND         ${CMAKE_SOURCE_DIR}/scripts/qemu/qemu-run.sh
        WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
        COMMENT "Launching Haven on QEMU arm64 virt"
    )
    if(CMAKE_OBJDUMP)
        add_custom_target(disasm
            DEPENDS haven
            COMMAND ${CMAKE_OBJDUMP} -d -M no-aliases $<TARGET_FILE:haven>
            COMMENT "Disassembling haven.elf"
        )
    endif()

# ═════════════════════════════════════════════════════════════════════════════
# Host build path - unit tests, integration tests, benchmarks
# ═════════════════════════════════════════════════════════════════════════════
else()

    enable_testing()
    add_subdirectory(tests)

    # Native haven_tool (drivers/guest-tools). It talks to the Linux guest
    # driver through ioctl(), so it is not built on Windows hosts.
    if(NOT WIN32 AND EXISTS ${CMAKE_SOURCE_DIR}/drivers/guest-tools/CMakeLists.txt)
        add_subdirectory(drivers/guest-tools)
    endif()

endif() # HAVEN_ARCH_ARM64

# ═════════════════════════════════════════════════════════════════════════════
# Targets available in all build configurations
# ═════════════════════════════════════════════════════════════════════════════

# verification: Coq + Isabelle proofs (delegates to verification/Makefile)
find_program(_MAKE NAMES gmake make REQUIRED)
add_custom_target(verification
    COMMAND ${_MAKE} -C ${CMAKE_SOURCE_DIR}/verification coq
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
    COMMENT "Building Coq proofs → build/verification/coq/"
)

# style-check
add_custom_target(style-check
    COMMAND ${CMAKE_SOURCE_DIR}/scripts/dev/style-check.sh
    COMMAND ${CMAKE_SOURCE_DIR}/scripts/compile/check-configs.sh
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
    COMMENT "Style and configuration checks"
)

# evidence packaging
add_custom_target(evidence
    COMMAND ${CMAKE_SOURCE_DIR}/scripts/evidence/package-evidence.sh
    WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
    COMMENT "Packaging thesis evidence artifacts"
)
