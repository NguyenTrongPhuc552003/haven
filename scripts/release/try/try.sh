#!/bin/sh
# Try HAVEN without hardware: two partitions on two emulated CPUs, then
# read-back of the enforced state, then the same with a seeded fault that
# only read-back notices.
#
# Needs: qemu-system-aarch64 (9.2 or later for the DMA part), python3, dtc.
#   macOS:          brew install qemu dtc
#   Debian, Ubuntu: sudo apt install qemu-system-arm python3 device-tree-compiler
#   Windows:        run this inside WSL2 (Ubuntu) with the apt line above
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"
OUT="$HERE/out"
DEV="virtio-rng-pci,disable-legacy=on,iommu_platform=on"

need() {
	command -v "$1" >/dev/null 2>&1 || { echo "try: missing $1. $2"; exit 2; }
}
need qemu-system-aarch64 "Install QEMU (see the top of this script)."
need python3 "Install Python 3."
need dtc "Install the device tree compiler (dtc or device-tree-compiler)."

ver=$(qemu-system-aarch64 --version | sed -n 's/.*version \([0-9]*\)\.\([0-9]*\).*/\1 \2/p')
set -- $ver
if [ "${1:-0}" -lt 9 ] || { [ "${1:-0}" -eq 9 ] && [ "${2:-0}" -lt 2 ]; }; then
	echo "try: QEMU ${1:-?}.${2:-?} found; 9.2 or later emulates the SMMU stage HAVEN uses for DMA."
	echo "     The run continues; expect the DMA grant to be withheld and read-back to say so."
fi
mkdir -p "$OUT"

# step EXPECTED LOG PATTERN COMMAND...: run a tool, show the lines that
# matter, and note a crash (a Python traceback) or an exit status outside
# EXPECTED, e.g. a probe failure (2): the script then exits 1
# (20261217-tooling-fixes T7). Read-back exits 1 for findings, which an
# older QEMU gives in step 2 (no DMA grant), so 0 and 1 are both expected.
BAD=0
step() {
	want=$1 log=$2 pat=$3
	shift 3
	rc=0
	"$@" >"$log" 2>&1 || rc=$?
	grep -E "$pat" "$log" || true
	case " $want " in
	*" $rc "*) ;;
	*)
		echo "   try: exit status $rc, expected one of: $want (log: $log)"
		BAD=1
		;;
	esac
	if grep -q "^Traceback (most recent call last)" "$log"; then
		echo "   try: a tool crashed (log: $log)"
		BAD=1
	fi
}

echo
echo "== 1/3  Two partitions on two CPUs (about 30 s)"
echo "   Partition A (CPU 0) prints on the UART; partition B (CPU 2) has no UART"
echo "   and reports through its own memory, which this script reads over QMP."
step 0 "$OUT/step1.log" '^HAVEN: CPU 2|^PARTITION_A: (Hello|UART|duty)|^partition B status|^ok|^MISSING|^partition-b-check' \
	python3 tools/partition-b-check.py images/good cortex-a72 60

echo
echo "== 2/3  Read-back: what the hardware enforces, compared with the grant"
step "0 1" "$OUT/step2.log" '^RESULT|FINDING|read at' \
	python3 tools/readback.py images/good grant.json "$OUT/good" --cpu cortex-a72 \
	--device "$DEV" --marker "IRQ test done"

echo
echo "== 3/3  The same with a seeded fault: HAVEN also maps partition B's memory"
echo "   into its own address space. Both partitions still work..."
step 0 "$OUT/step3a.log" '^partition-b-check' \
	python3 tools/partition-b-check.py images/fault-el2-maps-b cortex-a72 60
echo "   ...and only read-back notices:"
step 1 "$OUT/step3b.log" '^RESULT|FINDING|read at' \
	python3 tools/readback.py images/fault-el2-maps-b grant.json "$OUT/fault" --cpu cortex-a72 \
	--device "$DEV" --marker "IRQ test done"

echo
echo "Full logs and reports: $OUT"
echo "What this shows and how to build it yourself: README.md"
exit "$BAD"
