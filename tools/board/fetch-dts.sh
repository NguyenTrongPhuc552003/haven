#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Partition A's board device-tree inputs: the Linux v7.3 files for CIX P1
# (Orange Pi 6 Plus, sky1-xcp.dts) that tools/board/gen_partition_a.py
# reads, fetched from GitHub at the v7.3 commit and checked against the
# SHA-256 list the owner recorded with his copy (data/common/linux-dts-cix/
# v7.3/README.md, 2026-11-08). A changed byte fails (20261217-board-kit K3).
#
# Usage: tools/board/fetch-dts.sh OUTDIR
set -eu
OUT=${1:?usage: fetch-dts.sh OUTDIR}
COMMIT=c03c1a14507dfaf8b856c2608f9ac216021fc222
BASE=https://raw.githubusercontent.com/torvalds/linux/$COMMIT
mkdir -p "$OUT"
cd "$OUT"
cat > SHA256SUMS <<'SUMS'
43d84d2ab3ebc64a927834c2454f44e43d3387a5596df7a4c897d1ecdaf0eb9a  arch/arm64/boot/dts/cix/Makefile
adb93f101b1cc0e2557b277dfc8cefb3e662c9145abb2562dd6f205d4aa19fb1  arch/arm64/boot/dts/cix/sky1-orion-o6.dts
2315787016c4ac4d0ec8d9f489b0de903e4708e83b6e55e30281c51440c16041  arch/arm64/boot/dts/cix/sky1-pinfunc.h
7ba60a536b2a9b5007716331c883f4d85c6df189fa7a0469a378de95d443257e  arch/arm64/boot/dts/cix/sky1-power.h
cc96c9c9ccbbb6955e5e84b837103810b12194816e85807864a5a19c012f894c  arch/arm64/boot/dts/cix/sky1-xcp.dts
386626c419330751db71a19818813c93c1d647bc6281b62483105045bb433149  arch/arm64/boot/dts/cix/sky1.dtsi
2f4b994ed26939257707d101cec57a1108658c12262a3ac01e91fdc8a849a393  include/dt-bindings/clock/cix,sky1-audss-cru.h
4b6a87de48232b46ecfe6240606158d30db4476a737778ec9c24d5548b2cdf2e  include/dt-bindings/clock/cix,sky1.h
80dc56e8aa61b3681ee42fb0bfd34bf35ea2578ac6d82f1fa972b963667e8ff7  include/dt-bindings/interrupt-controller/arm-gic.h
392400a309a54ea5b1a2ac2e52773d3ab68e07323109b9aed88a69fedc74e082  include/dt-bindings/interrupt-controller/irq.h
f2ff90d396ff3ab857cc5aefee9d276b4da6bfb9a5c734fb31023d1397278cc0  include/dt-bindings/reset/cix,sky1-audss-cru.h
eee9072ec2cbfb9f686f829c048c9984234f82f6da8b8f794089f06cfb61b90d  include/dt-bindings/reset/cix,sky1-s5-system-control.h
7b213feec7826f547f1e9f7adad1cfedabcb73f3569699e86bb7ebf2d546f451  include/dt-bindings/reset/cix,sky1-system-control.h
SUMS
# A file already in OUTDIR (the workflow's cache) is not fetched again;
# every file, cached or fetched, is checked below. GitHub's raw host answers
# 429 at times, so a fetch is retried with a pause (A3-X2,
# docs/methodology/stage2/20261221-dts-cache).
fetched=0
while read -r _ path; do
	mkdir -p "$(dirname "$path")"
	if [ ! -s "$path" ]; then
		curl -fsSL --retry 5 --retry-delay 10 -o "$path" "$BASE/$path"
		fetched=$((fetched + 1))
	fi
done < SHA256SUMS
sha256sum -c --quiet SHA256SUMS
echo "fetch-dts: $(wc -l < SHA256SUMS) files of Linux v7.3 ($COMMIT) checked, $fetched fetched"
