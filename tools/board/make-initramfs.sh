#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Partition A's initramfs for the board kit: KDAL's scripts/ci/kunit-init.c
# as /init and kdal.ko, as CI's Linux job builds it (run_n.py's initramfs).
# Usage: tools/board/make-initramfs.sh KDAL_SRC KDAL_KO OUT.cpio
set -eu
KSRC=${1:?usage: make-initramfs.sh KDAL_SRC KDAL_KO OUT.cpio}
KO=${2:?}
OUT=${3:?}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
clang --target=aarch64-linux-gnu -ffreestanding -nostdlib -static -O2 -fno-stack-protector \
	-fuse-ld=lld -Wl,-e,_start -o "$WORK/init" "$KSRC/scripts/ci/kunit-init.c"
python3 "$KSRC/scripts/ci/mkcpio.py" "$OUT" "$WORK/init" "$KO"
echo "make-initramfs: $OUT ($(wc -c < "$OUT") bytes)"
