#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# The board kit's UEFI Shell scripts in QEMU (20261217-board-kit K4): the
# kit on a FAT32 image, QEMU virt with 6 GiB (RAM to 0x1_C000_0000, so the cix-p1 ranges
# exist), EDK2. Run 1: probe.nsh writes logs\probe.txt; verify-kit.py reads
# it. Run 2: boot-n3.nsh copies variant n3 to the root and starts the cix-p1
# loader, whose SHA-256 lines check-serial-sha.py compares with KIT.json.
# HAVEN itself cannot run on QEMU's machine (cix-p1 addresses); run 2 ends
# at the time limit once the loader has handed over.
# Usage: tools/board/smoke-kit.sh KIT_DIR WORK_DIR
set -euo pipefail
KIT=$(cd "${1:?usage: smoke-kit.sh KIT_DIR WORK_DIR}" && pwd)
WORK=${2:?usage: smoke-kit.sh KIT_DIR WORK_DIR}
HERE=$(cd "$(dirname "$0")" && pwd)
FW=""
for f in /usr/share/qemu-efi-aarch64/QEMU_EFI.fd /usr/share/AAVMF/AAVMF_CODE.fd; do
	[ -f "$f" ] && FW=$f && break
done
[ -n "$FW" ] || { echo "smoke-kit: no AArch64 EDK2 firmware (apt install qemu-efi-aarch64)"; exit 2; }
rm -rf "$WORK" && mkdir -p "$WORK"
cp "$FW" "$WORK/fw.fd" && chmod u+w "$WORK/fw.fd" && truncate -s 64M "$WORK/fw.fd"

# A real FAT32 image, as the owner's stick (QEMU's vvfat corrupts files
# the guest writes), filled and read back with mtools.
run() { # run NAME SCRIPT SECONDS
	img="$WORK/$1.img"
	mb=$(( $(du -sm "$KIT" | cut -f1) + 64 ))
	mkfs.vfat -F 32 -C "$img" $(( mb * 1024 )) >/dev/null
	mcopy -s -i "$img" "$KIT"/* ::/
	printf '%s\r\nreset -s\r\n' "$2" >"$WORK/startup.nsh"
	mcopy -o -i "$img" "$WORK/startup.nsh" ::/startup.nsh
	timeout "$3" qemu-system-aarch64 -machine virt,virtualization=on,gic-version=3 -cpu max \
		-smp 1 -m 6G -display none -monitor none -nic none -serial "file:$WORK/$1.log" \
		-drive if=pflash,format=raw,readonly=on,file="$WORK/fw.fd" \
		-drive file="$img",format=raw,media=disk || true
}

fail=0
run probe probe.nsh 180
mcopy -n -i "$WORK/probe.img" ::/logs/probe.txt "$WORK/probe.txt" 2>/dev/null || true
if [ -s "$WORK/probe.txt" ]; then
	echo "ok      probe.nsh wrote logs\\probe.txt"
	python3 "$HERE/verify_kit.py" "$WORK/probe.txt" | sed 's/^/        /' || true
	grep -aq "CurrentEL 0x0*2$" <(tr -d '\r\0' <"$WORK/probe.txt") ||
		{ echo "FAILED  CurrentEL 2 not in logs\\probe.txt"; fail=1; }
else
	echo "FAILED  probe.nsh did not write logs\\probe.txt"
	tail -20 "$WORK/probe.log"
	fail=1
fi

run boot boot-n3.nsh 120
if python3 "$HERE/check_serial_sha.py" "$WORK/boot.log" "$KIT/KIT.json" > "$WORK/boot-sha.txt"; then
	if grep -q "variants/n3/haven.bin" "$WORK/boot-sha.txt" && grep -q "variants/n3/partition-a.dtb" "$WORK/boot-sha.txt"; then
		echo "ok      boot-n3.nsh: the loader loaded variant n3 and every SHA-256 is the kit's"
	else
		echo "FAILED  boot-n3.nsh: not variant n3's files"; fail=1
	fi
	sed 's/^/        /' "$WORK/boot-sha.txt"
else
	echo "FAILED  boot-n3.nsh: loader lines missing or mismatched"
	cat "$WORK/boot-sha.txt"
	tr -d '\r' <"$WORK/boot.log" | grep -a "haven-boot\|boot:" | tail -20
	fail=1
fi
[ "$fail" = 0 ] && echo "smoke-kit: PASS" || echo "smoke-kit: FAIL"
exit "$fail"
