#!/usr/bin/env bash
# Build the HAVEN EFI tools (docs/methodology/stage2/20261109-uefi-loading/):
#   haven-probe.efi            read-only probe (L0)
#   haven-boot.efi             loader (L1b)
#   haven-boot-seed-mmu.efi    test-only: leaves the MMU on (never for a board)
#   haven-boot-seed-e2h.efi    test-only: sets HCR_EL2.E2H (never for a board)
#
# Usage: [PLATFORM=cix-p1] boot/efi/build.sh OUTDIR [CROSS_PREFIX]
#   PLATFORM      qemu-virt (default) or cix-p1 (boot/efi/layout.h)
#   CROSS_PREFIX  default: aarch64-linux-gnu- if found, else
#                 aarch64-unknown-linux-gnu-
# Fails if an ELF needs any relocation or has a .got, or if objcopy cannot
# write an AArch64 PE/COFF file. The loader's layout comes from HAVEN's own
# platform header (boot/efi/layout.h; PLATFORM selects it).
set -euo pipefail

OUT="${1:?usage: build.sh OUTDIR [CROSS_PREFIX]}"
SRC="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SRC/../.." && pwd)"
CROSS="${2:-}"
if [ -z "$CROSS" ]; then
	if command -v aarch64-linux-gnu-gcc >/dev/null; then CROSS=aarch64-linux-gnu-; else CROSS=aarch64-unknown-linux-gnu-; fi
fi
mkdir -p "$OUT"

CFLAGS=(-std=gnu11 -Os -Wall -Wextra -Werror -ffreestanding -fno-builtin
	-fpie -fvisibility=hidden -fno-stack-protector -fno-asynchronous-unwind-tables
	-mgeneral-regs-only -mstrict-align -I"$SRC")
case "${PLATFORM:-qemu-virt}" in
	qemu-virt) CFLAGS+=(-I"$ROOT/src/platform/qemu-virt") ;;
	cix-p1) CFLAGS+=(-I"$ROOT/src/platform/cix-p1" -DHAVEN_PLATFORM_CIX_P1)
		# FIRST_LIGHT=yes: the loader's console after ExitBootServices on
		# UART2, as HAVEN's first-light build (20261217-board-kit K2)
		[ "${FIRST_LIGHT:-no}" = yes ] && CFLAGS+=(-DHAVEN_CIX_FIRST_LIGHT) ;;
	*) echo "build.sh: unknown PLATFORM ${PLATFORM}" >&2; exit 1 ;;
esac

cc() { "${CROSS}gcc" "${CFLAGS[@]}" "$@"; }

# link NAME OBJ... : ELF, relocation and .got checks, then PE/COFF
link() {
	local name="$1"; shift
	"${CROSS}ld" -nostdlib -static -T "$SRC/efi.lds" "$@" -o "$OUT/$name.elf"
	if "${CROSS}readelf" -r "$OUT/$name.elf" | grep -q "^Relocation section"; then
		echo "build.sh: $name.elf needs relocations" >&2
		exit 1
	fi
	if "${CROSS}readelf" -S "$OUT/$name.elf" | grep -q "\.got"; then
		echo "build.sh: $name.elf has a .got" >&2
		exit 1
	fi
	"${CROSS}objcopy" -O pei-aarch64-little --subsystem efi-app \
		--file-alignment 512 --section-alignment 4096 \
		"$OUT/$name.elf" "$OUT/$name.efi"
	echo "build.sh: $OUT/$name.efi ($(wc -c <"$OUT/$name.efi") bytes)"
}

"${CROSS}objcopy" --version | head -1
cc -c "$SRC/efi_lib.c" -o "$OUT/efi_lib.o"
cc -c "$SRC/probe.c" -o "$OUT/probe.o"
link haven-probe "$OUT/probe.o" "$OUT/efi_lib.o"

cc -c "$SRC/sha256.c" -o "$OUT/sha256.o"
cc -c "$SRC/boot.c" -o "$OUT/boot.o"
# SEEDS=no: the board build, without the seeded-fault loaders, which must
# never reach a board (20261217-tooling-fixes T2)
variants=("" seed-mmu seed-e2h)
[ "${SEEDS:-yes}" = no ] && variants=("")
if [ "${FIRST_LIGHT:-no}" = yes ]; then
	[ "${PLATFORM:-qemu-virt}" = cix-p1 ] || { echo "build.sh: FIRST_LIGHT=yes is for PLATFORM=cix-p1" >&2; exit 1; }
	variants=(first-light)
fi
for v in "${variants[@]}"; do
	def=()
	[ "$v" = seed-mmu ] && def=(-DSEED_MMU)
	[ "$v" = seed-e2h ] && def=(-DSEED_E2H)
	# first-light: CFLAGS already carry the define; only the name differs
	cc ${def[@]+"${def[@]}"} -c "$SRC/handoff.S" -o "$OUT/handoff${v:+-$v}.o"
	link "haven-boot${v:+-$v}" "$OUT/boot.o" "$OUT/handoff${v:+-$v}.o" "$OUT/sha256.o" "$OUT/efi_lib.o"
done
