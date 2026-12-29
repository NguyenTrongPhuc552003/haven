#!/usr/bin/env sh
set -eu

CC_BIN="${CC:-cc}"

# Benchmarks are always compiled, but only run with HAVEN_BENCH=1: the
# temporal isolation benchmark spins on the wall clock for about 7 minutes.
run_bench() {
	if [ "${HAVEN_BENCH:-0}" = 1 ]; then
		"$@"
	else
		echo "[bench] skipped $1 (set HAVEN_BENCH=1 to run)"
	fi
}

echo "[test] running unit tests"
mkdir -p build/tests

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_core_stubs.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	-o build/tests/test_core_stubs

./build/tests/test_core_stubs

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_smmu_dma.c \
	src/core/mm/stage2.c \
	src/core/dma/smmu.c \
	-o build/tests/test_smmu_dma

./build/tests/test_smmu_dma

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -I. \
	tests/unit/test_stage2_attrs.c \
	src/core/mm/stage2.c \
	-o build/tests/test_stage2_attrs

./build/tests/test_stage2_attrs

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -I. \
	tests/unit/test_stage2_shared.c \
	src/core/mm/stage2.c \
	-o build/tests/test_stage2_shared

./build/tests/test_stage2_shared

# HAVEN's reserved ranges per platform and console (20261229-a5-haven, H5-3)
for _rv in "default:" "console1:-DHAVEN_CONSOLE_UART=1" \
	"cix:-DHAVEN_PLATFORM_CIX_P1" \
	"cix_fl:-DHAVEN_PLATFORM_CIX_P1 -DHAVEN_CIX_FIRST_LIGHT"; do
	# shellcheck disable=SC2086
	"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -I. ${_rv#*:} \
		tests/unit/test_stage2_reserved.c \
		src/core/mm/stage2.c \
		-o "build/tests/test_stage2_reserved_${_rv%%:*}"
	"./build/tests/test_stage2_reserved_${_rv%%:*}"
done

# Rollback of a partly mapped region, fake arch layer (H5-7)
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -I. -DHAVEN_ARCH_ARM64 \
	tests/unit/test_stage2_rollback.c \
	src/core/mm/stage2.c \
	-o build/tests/test_stage2_rollback

./build/tests/test_stage2_rollback

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -I. \
	tests/unit/test_smmu_ste.c \
	-o build/tests/test_smmu_ste

./build/tests/test_smmu_ste

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_el2_exceptions.c \
	src/core/exc/el2_exceptions.c \
	-o build/tests/test_el2_exceptions

./build/tests/test_el2_exceptions

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_vgic.c \
	src/core/irq/vgic.c \
	-o build/tests/test_vgic

./build/tests/test_vgic

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -DHAVEN_VGIC_NR_IRQS=352U \
	tests/unit/test_vgic_wide.c \
	src/core/irq/vgic.c \
	-o build/tests/test_vgic_wide

./build/tests/test_vgic_wide

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -I. \
	tests/unit/test_partition_layout.c \
	src/core/partition.c \
	-o build/tests/test_partition_layout

./build/tests/test_partition_layout

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -I. \
	-DHAVEN_PLATFORM_CIX_P1 -DHAVEN_PART_A_DTB_IPA=0x110000000 \
	tests/unit/test_partition_layout.c \
	src/core/partition.c \
	-o build/tests/test_partition_layout_cix

./build/tests/test_partition_layout_cix

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -I. \
	-DHAVEN_PLATFORM_CIX_P1 -DHAVEN_PART_A_DTB_IPA=0x110000000 \
	-DHAVEN_PART_A_VCPUS=8 \
	tests/unit/test_partition_layout.c \
	src/core/partition.c \
	-o build/tests/test_partition_layout_cix8

./build/tests/test_partition_layout_cix8

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_sysreg_trap.c \
	src/core/exc/sysreg_trap.c \
	src/core/exc/mmio.c \
	src/core/irq/vgic.c \
	-o build/tests/test_sysreg_trap

./build/tests/test_sysreg_trap

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_mmio.c \
	src/core/exc/mmio.c \
	-o build/tests/test_mmio

./build/tests/test_mmio

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_psci.c \
	src/core/exc/psci.c \
	-o build/tests/test_psci

./build/tests/test_psci

# The four tests tests/CMakeLists.txt builds that this list lacked
# (20261217-tooling-fixes T6)
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_gicr_frames.c \
	src/core/irq/gicr_frames.c \
	-o build/tests/test_gicr_frames
./build/tests/test_gicr_frames

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_lr.c \
	src/core/irq/lr.c \
	-o build/tests/test_lr
./build/tests/test_lr

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -Iboot/efi -Isrc/platform/qemu-virt \
	tests/unit/test_boot_layout.c \
	-o build/tests/test_boot_layout
./build/tests/test_boot_layout

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude -Iboot/efi -Isrc/platform/cix-p1 \
	-DHAVEN_PLATFORM_CIX_P1 \
	tests/unit/test_boot_layout.c \
	-o build/tests/test_boot_layout_cix
./build/tests/test_boot_layout_cix

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_boot_protocol.c \
	src/core/boot_protocol.c \
	-o build/tests/test_boot_protocol

./build/tests/test_boot_protocol

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_timer.c \
	src/core/time/timer.c \
	-o build/tests/test_timer

./build/tests/test_timer

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_iommu_policy.c \
	src/core/iommu/iommu_policy.c \
	-o build/tests/test_iommu_policy

./build/tests/test_iommu_policy

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_guest_uart.c \
	src/guest/drivers/uart.c \
	-o build/tests/test_guest_uart

./build/tests/test_guest_uart

"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/unit/test_freertos_integration.c \
	tests/common/printk_stub.c \
	src/guest/rtos/freertos_integration.c \
	-o build/tests/test_freertos_integration

./build/tests/test_freertos_integration

echo "[test] running integration isolation flow"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/integration/test_isolation_flow.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	src/core/dma/smmu.c \
	src/core/time/timer.c \
	src/core/iommu/iommu_policy.c \
	src/core/exc/el2_exceptions.c \
	-o build/tests/test_isolation_flow

./build/tests/test_isolation_flow

echo "[test] running integration negative isolation flow"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/integration/test_isolation_negative.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	src/core/dma/smmu.c \
	src/core/exc/el2_exceptions.c \
	src/core/time/timer.c \
	-o build/tests/test_isolation_negative

./build/tests/test_isolation_negative

echo "[test] running fault-injection matrix"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/integration/test_fault_injection.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	src/core/dma/smmu.c \
	src/core/time/timer.c \
	src/core/iommu/iommu_policy.c \
	src/core/exc/el2_exceptions.c \
	-o build/tests/test_fault_injection

./build/tests/test_fault_injection

echo "[test] running SMMU hardware integration test"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/integration/test_smmu_hardware.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/dma/smmu.c \
	-o build/tests/test_smmu_hardware

./build/tests/test_smmu_hardware

echo "[test] running spatial isolation boundary tests"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/isolation/test_spatial_isolation.c \
	src/core/mm/stage2.c \
	src/core/iommu/iommu_policy.c \
	src/core/dma/smmu.c \
	-o build/tests/test_spatial_isolation

./build/tests/test_spatial_isolation

echo "[test] running temporal isolation boundary tests"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/isolation/test_temporal_isolation.c \
	tests/common/printk_stub.c \
	src/core/sched/budget.c \
	src/core/irq/ownership.c \
	src/core/time/timer.c \
	-o build/tests/test_temporal_isolation

./build/tests/test_temporal_isolation

echo "[test] running hypervisor invariant self-tests"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/selftests/test_hypervisor_invariants.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	src/core/time/timer.c \
	src/core/iommu/iommu_policy.c \
	src/core/dma/smmu.c \
	src/core/exc/el2_exceptions.c \
	-o build/tests/test_hypervisor_invariants

./build/tests/test_hypervisor_invariants

echo "[test] running two-partition isolation demo"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/demos/demo_two_partition.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	src/core/dma/smmu.c \
	src/core/time/timer.c \
	src/core/iommu/iommu_policy.c \
	src/core/exc/el2_exceptions.c \
	-o build/tests/demo_two_partition
./build/tests/demo_two_partition

echo "[test] running isolation latency benchmark"
mkdir -p build/benchmarks
"$CC_BIN" -std=c11 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Werror -Iinclude \
	tests/benchmarks/bench_isolation_latency.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	src/core/dma/smmu.c \
	src/core/time/timer.c \
	src/core/iommu/iommu_policy.c \
	-o build/tests/bench_isolation_latency
run_bench ./build/tests/bench_isolation_latency

echo "[test] running temporal isolation benchmark"
"$CC_BIN" -std=c11 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Werror -Iinclude \
	tests/benchmarks/bench_temporal_isolation.c \
	tests/common/printk_stub.c \
	src/core/sched/budget.c \
	src/core/time/timer.c \
	-o build/tests/bench_temporal_isolation
run_bench ./build/tests/bench_temporal_isolation

echo "[test] running stage-2 fault containment benchmark"
"$CC_BIN" -std=c11 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Werror -Iinclude \
	tests/benchmarks/bench_stage2_fault.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	-o build/tests/bench_stage2_fault
run_bench ./build/tests/bench_stage2_fault

echo "[test] running SMMU DMA policy benchmark"
"$CC_BIN" -std=c11 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Werror -Iinclude \
	tests/benchmarks/bench_smmu_policy.c \
	tests/common/printk_stub.c \
	src/core/dma/smmu.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	-o build/tests/bench_smmu_policy
run_bench ./build/tests/bench_smmu_policy

echo "[test] running secondary CPU isolation policy test"
"$CC_BIN" -std=c11 -Wall -Wextra -Werror -Iinclude \
	tests/integration/test_secondary_cpu_isolation.c \
	tests/common/printk_stub.c \
	src/core/mm/stage2.c \
	src/core/irq/ownership.c \
	src/core/sched/budget.c \
	-o build/tests/test_secondary_cpu_isolation

./build/tests/test_secondary_cpu_isolation

echo "[test] validating configuration schema"
./scripts/compile/check-configs.sh

echo "[test] done"
