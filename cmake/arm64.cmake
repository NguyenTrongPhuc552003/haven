# Haven ARM64 cross-compile toolchain file
# Usage: cmake -S . -B build -DCMAKE_TOOLCHAIN_FILE=cmake/arm64.cmake

set(CMAKE_SYSTEM_NAME      Generic)
set(CMAKE_SYSTEM_PROCESSOR aarch64)

# The cross-compiler: CROSS_COMPILE from the environment when it is set
# (scripts/compile/build-arm64.sh passes its choice), else the first found of
# (the same order as that script; 20261219-toolchain-prefix, HT-12):
#   1. aarch64-linux-gnu-         - Ubuntu/Debian gcc-aarch64-linux-gnu (CI)
#   2. aarch64-unknown-linux-gnu- - Linaro / crosstool-ng
#   3. aarch64-elf-               - Homebrew aarch64-elf-gcc
#   4. aarch64-none-elf-          - Arm GNU Toolchain (bare metal)
if(DEFINED ENV{CROSS_COMPILE} AND NOT "$ENV{CROSS_COMPILE}" STREQUAL "")
    set(CROSS_PREFIX "$ENV{CROSS_COMPILE}")
    find_program(_CROSS_GCC_PROBE_ENV "${CROSS_PREFIX}gcc")
    if(NOT _CROSS_GCC_PROBE_ENV)
        message(FATAL_ERROR "CROSS_COMPILE=${CROSS_PREFIX}: ${CROSS_PREFIX}gcc not found")
    endif()
else()
    unset(CROSS_PREFIX)
    foreach(_prefix aarch64-linux-gnu- aarch64-unknown-linux-gnu- aarch64-elf- aarch64-none-elf-)
        find_program(_CROSS_GCC_PROBE_${_prefix} "${_prefix}gcc")
        if(_CROSS_GCC_PROBE_${_prefix})
            set(CROSS_PREFIX ${_prefix})
            break()
        endif()
    endforeach()
    if(NOT DEFINED CROSS_PREFIX)
        message(FATAL_ERROR
            "No AArch64 cross-compiler found. Install one of:\n"
            "  Ubuntu/Debian: sudo apt-get install gcc-aarch64-linux-gnu\n"
            "  Homebrew:      brew install aarch64-elf-gcc\n"
            "Or set CROSS_COMPILE (for example CROSS_COMPILE=aarch64-none-elf-).")
    endif()
endif()

set(CMAKE_C_COMPILER   ${CROSS_PREFIX}gcc)
set(CMAKE_ASM_COMPILER ${CROSS_PREFIX}gcc)
set(CMAKE_LINKER       ${CROSS_PREFIX}ld)
set(CMAKE_AR           ${CROSS_PREFIX}ar    CACHE FILEPATH "Archiver")
set(CMAKE_OBJCOPY      ${CROSS_PREFIX}objcopy CACHE FILEPATH "objcopy")
set(CMAKE_OBJDUMP      ${CROSS_PREFIX}objdump CACHE FILEPATH "objdump")
set(CMAKE_SIZE         ${CROSS_PREFIX}size    CACHE FILEPATH "size")

# Bare-metal: suppress CMake's default link test (would fail without libc).
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)

# Sysroot isolation - do not search host paths.
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)

# Signal to CMakeLists.txt that this is an ARM64 bare-metal build.
set(HAVEN_ARCH_ARM64 ON CACHE BOOL "Build for ARM64 bare-metal" FORCE)

