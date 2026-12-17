#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# HAVEN for each board-kit variant (20261217-board-kit K4), from the
# arm64-cix-p1-linux preset: OUT/<variant>/haven.bin (and guest_b.bin).
# The variants match tools/board/variant_grant.py.
# Usage: tools/board/build-variants.sh OUT
set -eu
OUT=${1:?usage: build-variants.sh OUT}
build() {
	v=$1
	shift
	cmake --preset arm64-cix-p1-linux -B "$OUT/$v" "$@" >/dev/null
	cmake --build "$OUT/$v" >/dev/null
	echo "build-variants: $v: $(wc -c < "$OUT/$v/haven.bin") bytes"
}
build n2 -DHAVEN_PART_A_VCPUS=2
build n3 -DHAVEN_PART_A_VCPUS=3
build n8
build b2 -DHAVEN_PART_B_VCPUS=2
build first-light -DHAVEN_PART_A_VCPUS=2 -DHAVEN_CIX_FIRST_LIGHT=ON
