#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Lay out the board kit: what the owner copies to a FAT32 USB stick for the
Orange Pi 6 Plus (20261217-board-kit K4 and K5). Nothing here flashes
anything; the stick's startup.nsh only prints the steps.

Inputs are files CI built from one commit (board-kit.yml):
  --efi DIR            haven-boot.efi, haven-probe.efi (PLATFORM=cix-p1, no seeds)
  --first-light-efi F  haven-boot-first-light.efi (FIRST_LIGHT=yes)
  --builds DIR         DIR/<variant>/haven.bin for every variant, DIR/n8/guest_b.bin
  --image F            the SDK kernel Image (raw, not gzipped)
  --cpio F             initramfs.cpio (KDAL's init and kdal.ko)
  --dts DIR            tools/board/fetch-dts.sh output
  --tag T              the kit's tag (board-YYYYMMDD.N, or a pull request's name)

Usage: make_kit.py --out DIR [the inputs above]
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import variant_grant  # noqa: E402

VARIANTS = variant_grant.VARIANTS
ACTIVE = "n2"  # the variant at the stick's root until a boot-*.nsh copies another
INITRD_IPA = 0x111000000  # CIX_PART_A_INITRD_IPA (src/platform/cix-p1/memory.h)
LAYOUT = {
    "haven": {"pa": "0xF0000000", "size": "0x800000"},
    "partition_a_ram": {"pa": "0x100000000", "size": "0x80000000"},
    "partition_b_ram": {"pa": "0xE0000000", "size": "0x4000000"},
    "partition_a_dtb_ipa": "0x110000000",
    "partition_a_initrd_ipa": hex(INITRD_IPA),
    "boot_cpu_mpidr": "0x400",
}
EMULATED = ["--emulated", "0x0E010000+0x10000", "--emulated", "0x0E090000+0x100000"]
MARKERS = {
    "loader": ["haven-boot: load haven.bin", "haven-boot: load Image", "haven-boot: load partition-a.dtb"],
    "haven": ["HAVEN: partition A IRQs assigned", "partition A vCPU 1 started"],
    "linux_on_uart2_except_first_light": ["KDAL-DEMAND-END", "HOTPLUG-OFF ok"],
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd):
    subprocess.run(cmd, check=True)


def write(path, text):
    with open(path, "w", newline="\r\n" if path.endswith((".nsh", ".TXT", ".txt")) else "\n") as f:
        f.write(text)


def find_volume():
    """UEFI Shell lines that make the kit's volume current (no fixed fs0:)."""
    return ("@echo -off\n"
            "for %i in 0 1 2 3 4 5 6 7 8 9\n"
            "  if exist fs%i:\\HAVENKIT.TXT then\n"
            "    fs%i:\n"
            "    goto kit\n"
            "  endif\n"
            "endfor\n"
            "echo \"no volume holds HAVENKIT.TXT: is the kit's stick in?\"\n"
            "goto end\n"
            ":kit\n")


def nsh_scripts(out):
    write(os.path.join(out, "startup.nsh"),
          "@echo -off\n"
          "echo \"HAVEN board kit. Nothing boots by itself; see README.txt.\"\n"
          "echo \"  1. probe.nsh          read-only: logs\\probe.txt, logs\\memmap.txt\"\n"
          "echo \"  2. on the Mac:        python3 host/verify-kit.py logs/probe.txt\"\n"
          "echo \"  3. boot-first-light.nsh, then boot-n2.nsh, boot-n3.nsh, boot-n8.nsh, boot-b2.nsh\"\n"
          "echo \"     power off between boots\"\n")
    write(os.path.join(out, "probe.nsh"),
          find_volume() +
          "echo \"probe: firmware view only, nothing is loaded or changed\"\n"
          "haven-probe.efi\n"
          "haven-probe.efi >a logs\\probe.txt\n"
          "memmap >a logs\\memmap.txt\n"
          "ver >a logs\\shell.txt\n"
          "echo \"probe: written to logs; run host/verify-kit.py on the Mac before any boot\"\n"
          ":end\n")
    for v in VARIANTS:
        loader = "haven-boot-first-light.efi" if v == "first-light" else "haven-boot.efi"
        write(os.path.join(out, f"boot-{v}.nsh"),
              find_volume() +
              f"echo \"boot: variant {v} (variants\\{v}), loader {loader}\"\n"
              f"cp -q variants\\{v}\\haven.bin haven.bin\n"
              f"cp -q variants\\{v}\\partition-a.dtb partition-a.dtb\n"
              f"{loader}\n"
              f"echo \"boot: {loader} returned: HAVEN did not start, see the lines above\"\n"
              ":end\n")


README = """HAVEN board kit {tag}

For the Orange Pi 6 Plus (CIX P1). Nothing on this stick flashes anything,
and nothing starts by itself: removing the stick undoes everything.

1. On the Mac: shasum -a 256 -c SHA256SUMS, then copy every file to a
   FAT32 USB stick (keep the folders).
2. Serial: a 3.3 V adapter on J135 (UART2: pin 1 TX, pin 3 RX, pins 5/6
   GND), 115200 8N1, logging to a file from power-on.
3. Stock vendor Linux first: sudo sh linux/capture.sh /media/<stick> (read
   only; writes logs/linux-*).
4. Firmware setup: photograph the version page; note ACPI or DT.
5. UEFI Shell: probe.nsh. On the Mac: python3 host/verify-kit.py
   logs/probe.txt. Boot only if it passes.
6. boot-first-light.nsh (HAVEN prints on UART2; Linux runs without a
   console), then boot-n2.nsh, boot-n3.nsh, boot-n8.nsh, boot-b2.nsh. Power
   off between boots. After each: python3 host/check-serial-sha.py
   <serial log> KIT.json.
7. Copy logs/ and the serial logs back to the Mac.
"""

CAPTURE = """#!/bin/sh
# Stock vendor Linux on the Orange Pi 6 Plus: read-only capture of what the
# board kit needs before HAVEN boots (CPU features for the EL1 boot
# protocol rows, ACPI tables, memory map). Writes only under STICK/logs.
# Usage: sudo sh linux/capture.sh STICK
set -u
STICK=${1:?usage: capture.sh STICK (the kit's mount point)}
OUT="$STICK/logs/linux-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
uname -a > "$OUT/uname.txt" 2>&1
cat /proc/cpuinfo > "$OUT/cpuinfo.txt" 2>&1
dmesg > "$OUT/dmesg.txt" 2>&1
cat /proc/iomem > "$OUT/iomem.txt" 2>&1
for c in /sys/devices/system/cpu/cpu[0-9]*; do
	n=$(basename "$c")
	for r in "$c"/regs/identification/*; do
		[ -r "$r" ] && echo "$n $(basename "$r") $(cat "$r")"
	done
done > "$OUT/id-regs.txt" 2>&1
[ -r /proc/config.gz ] && zcat /proc/config.gz > "$OUT/kernel-config.txt" 2>&1
[ -r /sys/firmware/fdt ] && cp /sys/firmware/fdt "$OUT/fdt.dtb" 2>/dev/null
if [ -d /sys/firmware/acpi/tables ]; then
	mkdir -p "$OUT/acpi"
	for t in IORT SPCR DBG2 GTDT APIC MCFG; do
		[ -r "/sys/firmware/acpi/tables/$t" ] && cp "/sys/firmware/acpi/tables/$t" "$OUT/acpi/" 2>/dev/null
	done
fi
echo "capture: written to $OUT"
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for a in ("--out", "--efi", "--first-light-efi", "--builds", "--image", "--cpio", "--dts", "--tag"):
        ap.add_argument(a, required=True)
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        shutil.rmtree(out)
    for d in ("variants", "linux", "host", "logs"):
        os.makedirs(os.path.join(out, d))
    write(os.path.join(out, "logs", "README.txt"), "probe.nsh and linux/capture.sh write here.\n")
    cpio_size = os.path.getsize(a.cpio)
    origin = {}

    def put(src, rel, what):
        dst = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        origin[rel] = what

    put(os.path.join(a.efi, "haven-boot.efi"), "haven-boot.efi", "boot/efi/build.sh, PLATFORM=cix-p1 SEEDS=no")
    put(os.path.join(a.efi, "haven-probe.efi"), "haven-probe.efi", "boot/efi/build.sh, PLATFORM=cix-p1 SEEDS=no")
    put(a.first_light_efi, "haven-boot-first-light.efi", "boot/efi/build.sh, PLATFORM=cix-p1 FIRST_LIGHT=yes")
    put(a.image, "Image", "the pinned ELMOS SDK kernel (ecosystem.lock.json), gunzipped")
    put(a.cpio, "initramfs.cpio", "KDAL's scripts/ci/kunit-init.c as /init and kdal.ko, at the pinned KDAL")
    put(os.path.join(a.builds, "n8", "guest_b.bin"), "guest_b.bin", "arm64-cix-p1-linux build")
    variants = []
    with open(variant_grant.BASE) as f:
        base = json.load(f)
    for v in VARIANTS:
        vd = os.path.join(out, "variants", v)
        os.makedirs(vd)
        g = variant_grant.derive(base, v)
        gpath = os.path.join(vd, "grant.json")
        with open(gpath, "w") as f:
            json.dump(g, f, indent=1)
            f.write("\n")
        origin[f"variants/{v}/grant.json"] = "tools/board/variant_grant.py"
        run([sys.executable, os.path.join(HERE, "gen_partition_a.py"), a.dts, gpath, vd,
             "--initrd", hex(INITRD_IPA), str(cpio_size)])
        os.remove(os.path.join(vd, "partition-a.dts"))
        origin[f"variants/{v}/partition-a.dtb"] = "tools/board/gen_partition_a.py, Linux v7.3 sky1-xcp.dts"
        run([sys.executable, os.path.join(ROOT, "tools", "readback", "dt_check.py"), gpath,
             os.path.join(vd, "partition-a.dtb"), "--partition", "1", *EMULATED, "--vgic-intids", "352"])
        put(os.path.join(a.builds, v, "haven.bin"), f"variants/{v}/haven.bin",
            f"arm64-cix-p1-linux preset, variant {v}")
        variants.append({"name": v, "partition_a_vcpus": variant_grant.a_vcpus(v),
                         "partition_b_vcpus": 2 if v == "b2" else 1, "first_light": v == "first-light",
                         "loader": "haven-boot-first-light.efi" if v == "first-light" else "haven-boot.efi",
                         "script": f"boot-{v}.nsh"})
    for f in ("haven.bin", "partition-a.dtb"):
        put(os.path.join(out, "variants", ACTIVE, f), f, f"variants/{ACTIVE}/{f} (active until a boot-*.nsh copies another)")
    nsh_scripts(out)
    for f in ("startup.nsh", "probe.nsh", *[f"boot-{v}.nsh" for v in VARIANTS]):
        origin[f] = "tools/board/make_kit.py"
    write(os.path.join(out, "HAVENKIT.TXT"), f"HAVEN board kit {a.tag}\n")
    write(os.path.join(out, "README.txt"), README.format(tag=a.tag))
    write(os.path.join(out, "linux", "capture.sh"), CAPTURE)
    for f in ("verify_kit.py", "check_serial_sha.py"):
        shutil.copyfile(os.path.join(HERE, f), os.path.join(out, "host", f.replace("_", "-")))
    for f in ("HAVENKIT.TXT", "README.txt", "logs/README.txt", "linux/capture.sh", "host/verify-kit.py",
              "host/check-serial-sha.py"):
        origin[f] = "tools/board/make_kit.py"
    lock = json.load(open(os.path.join(ROOT, "ecosystem.lock.json")))
    commit = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    files = []
    for rel in sorted(origin):
        p = os.path.join(out, rel)
        files.append({"path": rel, "size": os.path.getsize(p), "sha256": sha256(p), "from": origin[rel]})
    kit = {"schema": "haven-board-kit/1", "tag": a.tag, "haven_commit": commit, "lock": lock,
           "board": "Orange Pi 6 Plus (CIX P1)", "active_variant": ACTIVE, "variants": variants,
           "layout": LAYOUT, "markers": MARKERS, "files": files}
    with open(os.path.join(out, "KIT.json"), "w") as f:
        json.dump(kit, f, indent=1)
        f.write("\n")
    with open(os.path.join(out, "SHA256SUMS"), "w") as f:
        for e in files + [{"path": "KIT.json", "sha256": sha256(os.path.join(out, "KIT.json"))}]:
            f.write(f"{e['sha256']}  {e['path']}\n")
    check(out)
    print(f"make_kit: {a.tag}: {len(files) + 1} files, variants {', '.join(VARIANTS)}, active {ACTIVE}")
    return 0


# What haven-boot.efi accepts (boot/efi/layout.h from cix-p1's memory.h):
# a file larger than its range is refused on the board
MAX = {"haven.bin": 0x800000, "Image": 0x8000000, "partition-a.dtb": 0x200000,
       "initramfs.cpio": 0x20000000, "guest_b.bin": 0x4000000}


def check(out):
    """The layout the loader and the scripts rely on (K4)."""
    too_big = [f"{f} ({os.path.getsize(os.path.join(out, f))} > {m})" for f, m in MAX.items()
               if os.path.getsize(os.path.join(out, f)) > m]
    for v in VARIANTS:
        for f in ("haven.bin", "partition-a.dtb"):
            p = os.path.join(out, "variants", v, f)
            if os.path.getsize(p) > MAX[f]:
                too_big.append(f"variants/{v}/{f}")
    if too_big:
        raise SystemExit(f"make_kit: larger than the loader's ranges: {too_big}")
    need = ["HAVENKIT.TXT", "KIT.json", "SHA256SUMS", "startup.nsh", "probe.nsh", "haven-boot.efi",
            "haven-probe.efi", "haven-boot-first-light.efi", "haven.bin", "Image", "partition-a.dtb",
            "initramfs.cpio", "guest_b.bin"] + [f"boot-{v}.nsh" for v in VARIANTS]
    need += [f"variants/{v}/{f}" for v in VARIANTS for f in ("haven.bin", "partition-a.dtb", "grant.json")]
    missing = [f for f in need if not os.path.isfile(os.path.join(out, f))]
    seeds = [f for f in os.listdir(out) if "seed" in f]
    if missing or seeds:
        raise SystemExit(f"make_kit: layout check failed: missing {missing}, seed loaders {seeds}")
    with open(os.path.join(out, "SHA256SUMS")) as f:
        for line in f:
            h, p = line.split(None, 1)
            if sha256(os.path.join(out, p.strip())) != h:
                raise SystemExit(f"make_kit: {p.strip()} does not match SHA256SUMS")


if __name__ == "__main__":
    sys.exit(main())
