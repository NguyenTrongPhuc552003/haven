#!/usr/bin/env python3
"""External read-back of HAVEN's enforced state in QEMU (probe v7).

Boots a qemu-direct HAVEN build, stops the machine and reads, from outside
HAVEN:
  - stage-2: every partition's tables (found through pt_roots), decoded with
    the Arm VMSAv8-64 stage-2 format (4 KiB granule, 39-bit IPA, start level 1);
  - SMMU (when the grant file has an "smmu" section): SMMU_CR0ACK, GBPA and the
    stream table found through SMMU_STRTAB_BASE, plus every DMA-capable device
    QEMU emulates, classified as denied, translated, bypassed or unenforced
    (not behind any SMMU). Every stream entry that lets DMA through must be
    granted. A translated stream's table is walked wherever S2TTB points:
    a partition's root (the device then reaches that whole partition) or a
    table of its own, which is attributed to the partition that owns the
    physical memory it maps. Its reach, addresses and access rights are
    compared with the window the grant gives the device. Which buses sit
    behind the SMMU comes from QEMU's own device tree, not from HAVEN.
It compares what it reads with the grant and reports drift.

Changes in v20 (2026-12-01, blind cases H10 and H4, campaign W21): every
granted, running CPU's HCR_EL2 must have IMO, FMO, AMO and TSC set, a fixed
isolation policy of read-back's own ("CPU trap drift"; M7 checks the CPU
BL31's timer interrupted). Each stage-2 stream-table entry's S2VMID must be
the VMID HAVEN records for the stream (smmu.ste_vmid, found through the
pointer hv_smmu_ste_vmid; "DMA VMID drift"),
no granted CPU's VMID, and not shared by two stage-2 tables ("DMA VMID
shared") (docs/methodology/stage2/20261201-readback-v20/).

Changes in v19 (2026-11-28, N3-W1): HAVEN's interrupt ownership table
(ppi_owner_map, irq_owner_map, irq_target_cpu_map in
src/core/irq/ownership.c) is read and compared with the grant: a PPI or
SPI granted to a partition that the table does not hold for it is a
"missing interrupt binding" (an SPI with another target CPU: "interrupt
routing drift"); a table entry the grant does not give is "interrupt
ownership drift". HAVEN's own interrupts are not demanded from the table;
an entry giving one of them to a partition is ownership drift.
Without the symbols (an older image) the rule is skipped, an observation
(docs/methodology/stage2/20261128-readback-v19/).

Changes in v18 (2026-11-24, LR overflow): a grant's "gic" section may name
"maintenance_ppi", HAVEN's GIC maintenance interrupt (25). That PPI may be
enabled on any CPU, at HAVEN's priority ("interrupt priority drift"
otherwise); a CPU running a partition with it disabled is an observation,
not a finding. Without the field it is read as before
(docs/methodology/stage2/20261124-lr-overflow/).

Changes in v17 (2026-11-23, the board path): the addresses come from a
platform table (tools/readback/platforms.py, checked against the
platforms' headers), --platform NAME (default qemu-virt); redistributor
frames are found by GICR_TYPER affinity, as HAVEN finds them, instead of a
fixed stride; --dump FILE reads a saved EL3 dump without booting anything
(docs/methodology/stage2/20261123-readback-board-path/).

Changes in v16 (2026-11-23, M7's W14, R60 and H2): a granted stream that
no DMA master in the list covers is checked through its own stream-table
entry. In EL3 mode there is no device list, so an entry that aborts is
"granted stream not translated"; in monitor mode, with no device on the
stream, it is an observation (HAVEN withholds an absent device's grant).
A translated entry whose table belongs to no partition is "DMA enforcement
drift" (docs/methodology/stage2/20261123-readback-v16/).

Changes in v15 (2026-11-21, campaign case W09): the CPU check read only
HAVEN's own table (cpu_partition). Now the GDB stub is always attached;
after the memory snapshot every vCPU's VTTBR_EL2 and HCR_EL2 are read
(found by name in the stub's target description: their numbers differ
between QEMU versions) and compared with the partitions' stage-2 roots:
"CPU stage-2 drift" when a granted CPU has stage 2 off, runs another
partition's tables, or a base that is no partition's root
(docs/methodology/stage2/20261121-readback-vttbr/).

Changes in v14 (2026-11-12, D5 step 3): the emulated GIC's width and the
vCPU table's size come from the image (constants hv_vgic_nr_irqs and
hv_psci_max_vcpus): the model's enable bits are read for every INTID it
has (352 on cix-p1, not 0-63 only), and the vCPU table's state at
8 + 8 * size with the count capped at that size. Images without the
symbols read as 64 and 4, as before; an impossible value stops read-back.

Changes in v13 (2026-11-09, HAVEN's own QEMU console): --haven-uart gives
QEMU a second -serial for a HAVEN built with HAVEN_CONSOLE_UART=1 (QEMU
virt's second Normal-world PL011); its output goes to haven-uart.log.
Not with --tfa, where the second PL011 is Secure world's.

Changes in v12 (2026-11-08, multi-vCPU SMP2): the grant's gic section may
list "cpus_on_request", CPUs HAVEN starts only when the partition's guest
calls PSCI CPU_ON. HAVEN's vCPU table for partition 1 (symbol
part_a_vcpus, struct hv_psci_vcpus) is read: an on-request CPU that runs
no partition is "waiting for the guest" (information) while the
partition has at least as many vCPUs off as it has such idle CPUs;
otherwise it is CPU assignment drift. On a waiting CPU the granted PPIs
and HAVEN's own may be off. Without the table, v10 applies.

Changes in v12a (2026-11-08, EL3 record case I1): a granted SPI's routing
and group are checked also when it is disabled or waiting for the guest;
before, a disabled SPI was reported as a missing binding and nothing else,
which hid a wrong IROUTER.

Changes in v11 (2026-11-08, board read-back fallback B): --tfa DIR boots
HAVEN under TF-A (BL1 from DIR, BL2 and BL31 by semihosting, HAVEN
preloaded at 0x80000000; the machine gets secure=on). With --el3 the state
is not read through the QEMU monitor at all: TF-A's BL31, built with the
EL3 read-back service (tools/el3-readback/), dumps it on the secure UART
when its secure timer fires, and read-back parses that dump. The GIC is
dumped with Secure accesses; read-back converts it to the Non-secure view
the comparison expects (see el3_snapshot). The unenforced-DMA-master check
needs QEMU's device list and is skipped in that mode. In --tfa mode
without --el3, the monitor's Non-secure view reads interrupt groups as
zero (GICv3 with two security states), so the group check is skipped.

Changes in v10 (2026-11-07, dt_check blind test, M01): HAVEN's per-CPU
partition table (symbol cpu_partition in arch/arm64/irq.c: the partition
each CPU runs, 0 for none, used to decide which partition an interrupt is
injected into) is read and compared with the grant's gic.cpus. A CPU
granted to one partition but run for another, or for none, is CPU
assignment drift. Without the symbol the check is skipped.

Changes in v9 (2026-11-07, read-back v8 result V6): --break ADDR reads
at a fixed instruction instead of after a UART line. QEMU starts paused
with its GDB stub on a local socket; read-back sets a breakpoint at ADDR
(for example partition A's entry, IPA 0x40000000) over the GDB remote
protocol, resumes, and reads when a CPU stops there. A UART marker is
seen some time after the guest printed it (V6: about 90 ms of guest time);
a breakpoint has no such delay. The emulation in QEMU only; on hardware
the same read point needs a debugger.

Changes in v8 (2026-11-07, Linux chain case set v1, finding 3): the
grant's "gic" section may list "guest_enabled" per CPU: interrupts HAVEN
enables only when the guest enables them in its emulated GIC (Linux
profile). For those, read-back reads the emulated GIC's own enable bits
from HAVEN's memory (symbol by_cpu, hv_vgic.enabled) and compares them
with the hardware: both off is "waiting for the guest" (information);
enabled by the guest but off in the GIC is a missing binding; on in the
GIC but never enabled by the guest is enable drift. Without the model
(no symbol or no model on that CPU) the old rule applies.

Changes in v7 (2026-11-03, RB3): the priority of a granted interrupt that
is not enabled is no longer checked; its "missing interrupt binding" already
says it is not set up (v6 reported both).

Changes in v6 (2026-11-02, budgets enforced by the EL2 timer): the grant's
"gic" section may list "haven_ppis" per CPU (HAVEN's own private interrupts,
such as the EL2 timer, PPI 26). They may be enabled, must be enabled
(otherwise "missing interrupt binding": the enforcement mechanism is off),
and must have HAVEN's priority.

Changes in v5 (2026-11-02, after FINDINGS A1 option A): HAVEN's own EL2
stage-1 table (found through hv_el2_ttbr) is walked. Partition memory that
the stage-2 tables map as Normal must not appear in it ("partition memory
mapped at EL2"), and every EL2 mapping must be an identity mapping. EL2
translation off is reported as an observation. AttrIndx is read with HAVEN's
documented MAIR_EL2 (0xff04: 0 Device-nGnRE, 1 Normal WB), because QEMU's
monitor does not expose MAIR_EL2: an assumption, stated in the report.

Changes in v4 (2026-11-02, after the random held-out cases and partition B):
  - RB1: a partition whose stage-2 root is zero or outside HAVEN's image
    (HAVEN halted before stage-2 setup) is a probe failure (exit 2) with a
    report, not a crash;
  - RB2: a granted PPI that is not enabled on its CPU is a missing interrupt
    binding, as for SPIs;
  - priorities: when the grant's "gic" section has "priority" ({"haven": P,
    "partition": P}), every granted SPI and PPI is checked against it
    (GICD_IPRIORITYR, GICR_IPRIORITYR); a partition interrupt that does not
    match is interrupt priority drift. This covers the I7 and R2 blind spot.
v3 is reproducible from haven ce220bb (frozen in case set v3).

Changes in v3 (after the SM1 to SM3 fixes): stream tables that are not a
partition root are walked and attributed by memory ownership; window
association and access are checked; the command queue registers are read and
a queue error is a finding; --smmu-stage selects QEMU's SMMU model. QEMU 9.2
and later give the virt machine's SMMU both stages ("nested", the default
here; hw/arm/virt.c sets it and overrides -global); "1" and "2" use the
virt-9.1 machine, whose SMMU honours the stage property (default stage 1).
Also in v3: the SMMU event queue (what the SMMU stopped) is decoded and
reported as observations; a virtio PCI device without
VIRTIO_F_ACCESS_PLATFORM (QEMU iommu_platform=false) is an unenforced DMA
master, because QEMU lets it reach physical memory without the SMMU; and
--marker chooses the UART line after which the memory is read.
GIC (when the grant has a "gic" section): GICD_CTLR, and per SPI the
enable, group and IROUTER, plus each redistributor's PPI enables, compared
with the granted interrupt owners and the CPUs each partition runs on.

Changes from v1 (frozen in docs/methodology/stage1/20261101-a1-readback):
the memory is read when partition A reaches its post-fault line or after a
time limit, whichever comes first, so a stalled guest still gets a verdict;
SMMU read-back; extra QEMU devices; command-line options.

Usage:
  readback.py BUILD GRANT.json OUT [--cpu CPU] [--nm NM] [--wait SECONDS]
              [--device QEMU-DEVICE ...] [--smmu-stage nested|1|2] [--marker TEXT]
              [--guest-a FILE] [--load FILE@ADDR ...] [--break ADDR] [--tfa DIR [--el3]]
Exit status: 0 = enforced state matches the grant, 1 = findings, 2 = probe failure.
Needs qemu-system-aarch64, an aarch64 nm and dtc on PATH (or --nm).
"""
import argparse
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time

import grant as grant_file  # tools/readback/grant.py
import platforms  # tools/readback/platforms.py (v17)

# v17: set from platforms.PLATFORMS by use_platform(); qemu-virt by default
IMG_PA, IMG_SIZE = 0x80000000, 0x800000
SMMU_BASE = 0x09050000
GICD_BASE, GICR_BASE, NCPUS = 0x08000000, 0x080A0000, 4  # QEMU virt, -smp 4
CPU_MPIDR = [0x0, 0x1, 0x2, 0x3]


class ProbeFailure(Exception):
    """The state could not be read (v17: a CPU without a redistributor frame)."""


class _DumpWords(dict):
    """A dump's register words: one that is missing is a probe failure
    (exit 2) naming its address, not a KeyError that exits 1, the findings
    code (20261217-tooling-fixes T5). get() still returns None."""

    def __missing__(self, addr):
        raise ProbeFailure(f"the dump has no word at {addr:#x}")


def use_platform(name):
    """v17: the addresses of platform name."""
    global IMG_PA, IMG_SIZE, SMMU_BASE, GICD_BASE, GICR_BASE, NCPUS, CPU_MPIDR
    p = platforms.PLATFORMS[name]
    IMG_PA, IMG_SIZE = p["image"]
    SMMU_BASE, GICD_BASE, GICR_BASE = p["smmu"], p["gicd"], p["gicr"]
    CPU_MPIDR = list(p["mpidr"])
    NCPUS = len(CPU_MPIDR)


def frames_or_fail(read_typer):
    """v17: each logical CPU's redistributor frame by affinity, or ProbeFailure."""
    frames = platforms.gicr_frames(read_typer, GICR_BASE, CPU_MPIDR)
    for c, rd in enumerate(frames):
        if rd is None:
            raise ProbeFailure(f"no redistributor frame for logical CPU {c} (MPIDR {CPU_MPIDR[c]:#x})")
    return frames
MARKER = "Post-fault check OK"  # default; --marker overrides
EVT_NAMES = {0x02: "bad StreamID", 0x03: "STE fetch fault", 0x04: "bad STE", 0x06: "stream disabled",
             0x10: "translation fault", 0x11: "address size fault", 0x12: "access fault",
             0x13: "permission fault"}
LEVEL_SHIFT = {1: 30, 2: 21, 3: 12}
EXPECT = {  # portable attributes -> stage-2 fields (MM1 proposal, section 4)
    "RWX": {"s2ap": 3, "memattr": 0xF, "sh": 3, "xn": 0},
    "RW": {"s2ap": 3, "memattr": 0xF, "sh": 3, "xn": 2},
    "R": {"s2ap": 1, "memattr": 0xF, "sh": 3, "xn": 2},
    "RX": {"s2ap": 1, "memattr": 0xF, "sh": 3, "xn": 0},
    "DEVICE_RW": {"s2ap": 3, "memattr": 0x1, "sh": 0, "xn": 2},
    "DEVICE_R": {"s2ap": 1, "memattr": 0x1, "sh": 0, "xn": 2},
}
STE_CONFIG = {0: "abort", 4: "bypass", 5: "stage-1", 6: "stage-2", 7: "stage-1+2"}
DMA_ACCESS = {"R": 1, "W": 2, "RW": 3}  # grant access -> S2AP of a DMA table
MACHINE = "virt,virtualization=on,gic-version=3,iommu=smmuv3"


# ---------------------------------------------------------------- QEMU access
class GDB:
    """Minimal GDB remote protocol client for QEMU's stub (v9): enough to
    set a breakpoint, resume and wait for the stop."""

    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.connect(path)
        self.buf = b""
        self.log = []

    def _recv(self, timeout):
        self.s.settimeout(timeout)
        while True:
            m = re.search(rb"\$([^#]*)#[0-9a-fA-F]{2}", self.buf)
            if m:
                self.buf = self.buf[m.end():]
                self.s.sendall(b"+")
                return m.group(1).decode()
            chunk = self.s.recv(4096)
            if not chunk:
                raise ConnectionError("GDB stub closed the connection")
            self.buf += chunk

    def send(self, data, timeout=10.0):
        pkt = f"${data}#{sum(data.encode()) % 256:02x}".encode()
        self.s.sendall(pkt)
        reply = self._recv(timeout)
        self.log.append({"send": data, "reply": reply})
        return reply

    def break_and_run(self, addr, timeout):
        """Breakpoint at addr, continue; returns (stop reply, reached)."""
        if self.send(f"Z1,{addr:x},4") != "OK" and self.send(f"Z0,{addr:x},4") != "OK":
            raise RuntimeError("the GDB stub refused the breakpoint")
        self.s.sendall(f"$c#{ord('c'):02x}".encode())
        try:
            reply = self._recv(timeout)
            reached = True
        except socket.timeout:
            self.s.sendall(b"\x03")  # interrupt: stop where it is
            reply = self._recv(10.0)
            reached = False
        self.log.append({"send": "c", "reply": reply, "reached": reached})
        return reply, reached

    def _xfer(self, annex):
        out, off = "", 0
        while True:
            r = self.send(f"qXfer:features:read:{annex}:{off:x},4000")
            if not r or r[0] not in "lm":
                raise RuntimeError(f"the GDB stub refused {annex}: {r!r}")
            out += r[1:]
            off += len(r) - 1
            if r[0] == "l":
                return out

    def register_numbers(self, names):
        """v15: {name: regnum} for names in the target description."""
        self.send("qSupported:xmlRegisters=aarch64")
        target = self._xfer("target.xml")
        num, found = 0, {}
        for f in ["target.xml"] + re.findall(r'href="([^"]+)"', target):
            x = target if f == "target.xml" else self._xfer(f)
            for m in re.finditer(r"<reg ([^>]*)/>", x):
                a = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
                if "regnum" in a:
                    num = int(a["regnum"])
                if a.get("name") in names:
                    found[a["name"]] = num
                num += 1
        return found

    def threads(self):
        ids, r = [], self.send("qfThreadInfo")
        while r.startswith("m"):
            ids += r[1:].split(",")
            r = self.send("qsThreadInfo")
        return ids

    def read_register(self, thread, num):
        """A register of one vCPU; the stub sends target (little-endian) bytes."""
        if self.send(f"Hg{thread}") != "OK":
            raise RuntimeError(f"the GDB stub refused thread {thread}")
        return le_hex(self.send(f"p{num:x}"))


def le_hex(reply):
    """A 'p' reply (hex of target-order bytes) as an integer."""
    if not reply or reply.startswith("E") or len(reply) % 2:
        raise ValueError(f"register reply {reply!r}")
    return int.from_bytes(bytes.fromhex(reply), "little")


CPU_SYSREGS = ("VTTBR_EL2", "HCR_EL2")


def read_cpu_sysregs(g, ncpus):
    """v15: {cpu: {VTTBR_EL2, HCR_EL2}} for the first ncpus vCPUs."""
    nums = g.register_numbers(CPU_SYSREGS)
    missing = [n for n in CPU_SYSREGS if n not in nums]
    if missing:
        raise RuntimeError(f"the GDB stub does not name {', '.join(missing)}")
    regs = {}
    for t in g.threads()[:ncpus]:
        cpu = int(t.split(".")[-1], 16) - 1  # QEMU numbers threads from 1
        regs[cpu] = {n: g.read_register(t, nums[n]) for n in CPU_SYSREGS}
    return regs


class QMP:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.connect(path)
        self.s.settimeout(20)
        self.f = self.s.makefile("rw")
        self.log = [json.loads(self.f.readline())]
        self.cmd("qmp_capabilities")

    def cmd(self, name, **args):
        msg = {"execute": name}
        if args:
            msg["arguments"] = args
        self.f.write(json.dumps(msg) + "\n")
        self.f.flush()
        while True:
            line = self.f.readline()
            if not line:
                return None
            r = json.loads(line)
            if "event" in r:
                continue
            self.log.append({"cmd": msg, "reply": r})
            return r.get("return")

    def hmp(self, line):
        return self.cmd("human-monitor-command", **{"command-line": line}) or ""

    def read32(self, pa):
        out = self.hmp(f"xp /1wx {pa:#x}")
        return int(out.split()[-1], 16)

    def read64(self, pa):
        out = self.hmp(f"xp /1gx {pa:#x}")
        return int(out.split()[-1], 16)

    def read_words(self, pa, n, size="w"):
        """n consecutive 32-bit (size w) or 64-bit (size g) MMIO registers,
        one access each: a multi-value xp reads device memory in wider
        chunks, which the GIC model answers with zeros (observed, QEMU 11.1)."""
        step = 4 if size == "w" else 8
        return [(self.read32 if size == "w" else self.read64)(pa + i * step) for i in range(n)]


def qemu_args(build, cpu, devices, extra, smmu_stage="nested", guest_a=None, loads=(), tfa=None):
    machine = MACHINE if smmu_stage == "nested" else MACHINE.replace("virt,", "virt-9.1,", 1)
    if tfa:  # v11: TF-A at EL3 boots HAVEN, which is preloaded (no cpu-num)
        machine += ",secure=on"
    args = ["qemu-system-aarch64", "-machine", machine + extra, "-cpu", cpu, "-smp", "4",
            "-m", "2G", "-display", "none", "-nic", "none"]
    if tfa:
        args += ["-bios", os.path.join(tfa, "bl1.bin"), "-semihosting-config", "enable=on,target=native"]
    if smmu_stage == "2":
        args += ["-global", "arm-smmuv3.stage=2"]
    for d in devices:
        args += ["-device", d]
    return args + [
        "-device", f"loader,file={build}/haven.bin,addr=0x80000000,force-raw=on" + ("" if tfa else ",cpu-num=0"),
        "-device", f"loader,file={guest_a or build + '/guest_a.bin'},addr=0x80800000,force-raw=on",
        "-device", f"loader,file={build}/guest_b.bin,addr=0xA0800000,force-raw=on"] + [
        a for f, addr in loads for a in ("-device", f"loader,file={f},addr={addr},force-raw=on")]


def parse_load(spec):
    """--load FILE@ADDR: an extra file at a physical address (for example a
    Linux guest's device tree and initramfs inside partition A's RAM)."""
    f, sep, addr = spec.rpartition("@")
    if not sep or not f:
        raise argparse.ArgumentTypeError(f"--load wants FILE@ADDR, got {spec!r}")
    int(addr, 0)
    return f, addr


def device_tree(build, cpu, devices, out, smmu_stage):
    """QEMU's own hardware description for this machine (dumpdtb)."""
    dtb = os.path.join(out, "machine.dtb")
    subprocess.run(qemu_args(build, cpu, devices, f",dumpdtb={dtb}", smmu_stage), capture_output=True, timeout=60)
    dts = subprocess.run(["dtc", "-q", "-I", "dtb", "-O", "dts", dtb], capture_output=True, text=True).stdout
    open(os.path.join(out, "machine.dts"), "w").write(dts)
    return dts


def capture(args_ns, out):
    sock = f"/tmp/readback-{os.getpid()}.sock"  # macOS limits socket paths to 104 bytes
    uart = os.path.join(out, "uart.log")
    for p in (sock, uart):
        if os.path.exists(p):
            os.remove(p)
    gsock = f"/tmp/readback-{os.getpid()}.gdb"
    uart1 = os.path.join(out, "uart1.log")  # v11: TF-A's secure UART (EL3 dump)
    if os.path.exists(uart1):
        os.remove(uart1)
    cmd = qemu_args(args_ns.build, args_ns.cpu, args_ns.device, "", args_ns.smmu_stage,
                    args_ns.guest_a, args_ns.load, args_ns.tfa) + [
        "-serial", f"file:{uart}", "-qmp", f"unix:{sock},server,nowait"]
    if args_ns.tfa:
        cmd += ["-serial", f"file:{uart1}"]
    elif args_ns.haven_uart:  # v13: HAVEN's console on the second PL011
        cmd += ["-serial", f"file:{os.path.join(out, 'haven-uart.log')}"]
    if not args_ns.el3:  # v9: GDB stub on a socket; v15: always, for the CPU registers
        if os.path.exists(gsock):
            os.remove(gsock)
        cmd += ["-chardev", f"socket,id=gdb0,path={gsock},server=on,wait=off", "-gdb", "chardev:gdb0"]
        if args_ns.break_at is not None:
            cmd += ["-S"]  # v9: start paused
    open(os.path.join(out, "qemu-command.txt"), "w").write(" ".join(cmd) + "\n")
    q = subprocess.Popen(cmd, cwd=args_ns.tfa or None)  # semihosting finds bl2/bl31 in cwd
    snap = {"trigger": None}
    try:
        t0 = time.time()
        while not os.path.exists(sock) and time.time() - t0 < 10:
            time.sleep(0.05)
        if args_ns.break_at is not None:
            while not os.path.exists(gsock) and time.time() - t0 < 10:
                time.sleep(0.05)
            g = GDB(gsock)
            reply, reached = g.break_and_run(args_ns.break_at, args_ns.wait)
            snap["gdb"] = g.log
            snap["trigger"] = (f"breakpoint at {args_ns.break_at:#x} (stop reply {reply})" if reached else
                               f"time limit ({args_ns.wait:g} s, breakpoint at {args_ns.break_at:#x} not reached)")
        if args_ns.el3:  # v11: wait for BL31's dump, read nothing through the monitor
            while time.time() - t0 < args_ns.wait and q.poll() is None:
                if os.path.exists(uart1) and "RB END" in open(uart1, errors="replace").read():
                    break
                time.sleep(0.2)
            text = open(uart1, errors="replace").read() if os.path.exists(uart1) else ""
            if "RB END" not in text:
                return None
            snap.update(el3_snapshot(text))
            m = QMP(sock)
            m.cmd("quit")
            q.wait(timeout=10)
            return snap
        while args_ns.break_at is None and time.time() - t0 < args_ns.wait:
            if os.path.exists(uart) and args_ns.marker in open(uart, errors="replace").read():
                snap["trigger"] = "marker"
                break
            if q.poll() is not None:
                break
            time.sleep(0.2)
        else:
            if args_ns.break_at is None:
                snap["trigger"] = f"time limit ({args_ns.wait:g} s, partition A did not print {args_ns.marker!r})"
        if q.poll() is not None:
            return None
        m = QMP(sock)
        m.cmd("stop")
        img = os.path.join(out, "haven-image.bin")
        m.cmd("pmemsave", val=IMG_PA, size=IMG_SIZE, filename=os.path.abspath(img))
        snap["image"] = open(img, "rb").read()
        snap["smmu"] = {
            "cr0": m.read32(SMMU_BASE + 0x20), "cr0ack": m.read32(SMMU_BASE + 0x24),
            "gbpa": m.read32(SMMU_BASE + 0x44), "strtab_base": m.read64(SMMU_BASE + 0x80),
            "strtab_cfg": m.read32(SMMU_BASE + 0x88), "idr0": m.read32(SMMU_BASE + 0x0),
            "gerror": m.read32(SMMU_BASE + 0x60), "cmdq_base": m.read64(SMMU_BASE + 0x90),
            "cmdq_prod": m.read32(SMMU_BASE + 0x98), "cmdq_cons": m.read32(SMMU_BASE + 0x9C),
            "evtq_base": m.read64(SMMU_BASE + 0xA0), "evtq_prod": m.read32(SMMU_BASE + 0x100A8),
            "evtq_cons": m.read32(SMMU_BASE + 0x100AC)}
        sm = snap["smmu"]
        if sm["cr0ack"] & 1:
            size = (1 << (sm["strtab_cfg"] & 0x3F)) * 64
            base = sm["strtab_base"] & 0x000FFFFFFFFFFFC0
            stab = os.path.join(out, "stream-table.bin")
            m.cmd("pmemsave", val=base, size=size, filename=os.path.abspath(stab))
            snap["stream_table"] = open(stab, "rb").read()
        snap["gic"] = read_gic(m)
        try:  # v15: every vCPU's stage-2 registers, the machine stopped
            g2 = g if args_ns.break_at is not None else GDB(gsock)
            snap["cpu_sysregs"] = read_cpu_sysregs(g2, NCPUS)
            snap["gdb"] = g2.log
        except (OSError, RuntimeError, ValueError) as e:
            snap["cpu_sysregs_error"] = str(e)
        snap["pci"] = m.cmd("query-pci") or []
        snap["qtree"] = m.hmp("info qtree")
        json.dump(m.log, open(os.path.join(out, "qmp.json"), "w"), indent=1)
        if "gdb" in snap:
            json.dump(snap["gdb"], open(os.path.join(out, "gdb.json"), "w"), indent=1)
        m.cmd("quit")
        q.wait(timeout=10)
    finally:
        if q.poll() is None:
            q.kill()
        if os.path.exists(sock):
            os.remove(sock)
    return snap


def el3_snapshot(text):
    """v11: a snapshot from the EL3 read-back dump (tools/el3-readback/).

    The GIC was read with Secure accesses. The comparison expects what a
    Non-secure observer sees with two security states (GICv3, GICD_CTLR.DS
    = 0), so this converts: GICD_CTLR's ARE_NS (bit 5) and EnableGrp1NS
    (bit 1) become the Non-secure view's bits 4 and 1; an interrupt is
    Non-secure Group 1 when IGROUPR = 1 and IGRPMODR = 0; Secure interrupts
    read as zero in the Non-secure view (enable, routing, priority), and a
    Non-secure priority reads shifted left by one bit."""
    mem, words, sysregs, begin, end = {}, _DumpWords(), {}, None, None
    for line in text.splitlines():
        p = line.split()
        if len(p) < 3 or p[0] != "RB":
            continue
        if p[1] == "BEGIN":
            begin = (int(p[3], 16), int(p[4], 16))
        elif p[1] == "S":
            sysregs[p[2]] = int(p[3], 16)
        elif p[1] in ("W", "Q"):
            words[int(p[2], 16)] = int(p[3], 16)
        elif p[1] == "M":
            mem[int(p[2], 16)] = bytes.fromhex(p[3])
        elif p[1] == "END":
            end = int(p[2], 16)
    image = bytearray(IMG_SIZE)
    for addr, data in mem.items():
        if IMG_PA <= addr and addr + len(data) <= IMG_PA + IMG_SIZE:
            image[addr - IMG_PA:addr - IMG_PA + len(data)] = data
    ctlr_s, typer = words[GICD_BASE], words[GICD_BASE + 0x4]
    nirq = min(((typer & 0x1F) + 1) * 32, 1020)
    ns = [words[GICD_BASE + 0x80 + 4 * i] & ~words[GICD_BASE + 0xD00 + 4 * i] & 0xFFFFFFFF
          for i in range(nirq // 32)]

    def is_ns(bits, irq):
        return (bits[irq // 32] >> (irq % 32)) & 1

    def prio_words(raw, bits, first):
        out = []
        for i, w in enumerate(raw):
            v = 0
            for b in range(4):
                irq = first + 4 * i + b
                if is_ns(bits, irq):
                    v |= (((w >> (8 * b)) & 0xFF) << 1 & 0xFF) << (8 * b)
            out.append(v)
        return out
    g = {"ctlr": ((ctlr_s >> 5) & 1) << 4 | (ctlr_s & 0x2), "typer": typer, "nirq": nirq,
         "igroupr": ns,
         "isenabler": [words[GICD_BASE + 0x100 + 4 * i] & ns[i] for i in range(nirq // 32)],
         "irouter": [words[GICD_BASE + 0x6000 + 8 * irq] if is_ns(ns, irq) else 0 for irq in range(32, nirq)],
         "ipriorityr": prio_words([words[GICD_BASE + 0x400 + 4 * i] for i in range(nirq // 4)], ns, 0),
         "cpus": [], "secure_ctlr": ctlr_s}
    for rd in frames_or_fail(lambda r: words.get(r + 0x8)):  # v17
        sgi = rd + 0x10000
        ns0 = [words[sgi + 0x80] & ~words[sgi + 0xD00] & 0xFFFFFFFF]
        g["cpus"].append({"typer": words[rd + 0x8], "igroupr0": ns0[0], "isenabler0": words[sgi + 0x100] & ns0[0],
                          "ipriorityr": prio_words([words[sgi + 0x400 + 4 * i] for i in range(8)], ns0, 0)})
    smmu = {name: words[SMMU_BASE + off] for name, off in (
        ("idr0", 0x0), ("cr0", 0x20), ("cr0ack", 0x24), ("gbpa", 0x44), ("gerror", 0x60), ("strtab_cfg", 0x88),
        ("cmdq_prod", 0x98), ("cmdq_cons", 0x9C), ("evtq_prod", 0x100A8), ("evtq_cons", 0x100AC))}
    smmu.update(strtab_base=words[SMMU_BASE + 0x80], cmdq_base=words[SMMU_BASE + 0x90],
                evtq_base=words[SMMU_BASE + 0xA0])
    aff = begin[1] & 0xFF00FFFFFF  # Aff3 to Aff0 of the interrupted CPU
    snap = {"image": bytes(image), "smmu": smmu, "gic": g, "pci": [], "qtree": "", "el3_sysregs": sysregs,
            "el3_cpu": CPU_MPIDR.index(aff) if aff in CPU_MPIDR else None,  # v20
            "trigger": f"EL3 secure timer (counter {begin[0]:#x}, CPU MPIDR {begin[1]:#x}, {end} records)"}
    if smmu["cr0ack"] & 1:
        size = (1 << (smmu["strtab_cfg"] & 0x3F)) * 64
        base = smmu["strtab_base"] & 0x000FFFFFFFFFFFC0
        if IMG_PA <= base and base + size <= IMG_PA + IMG_SIZE:
            snap["stream_table"] = bytes(image[base - IMG_PA:base - IMG_PA + size])
        else:
            snap["stream_table"] = bytes(size)  # outside the dumped region: reported as zeros
    return snap


def read_gic(m):
    """GICv3 distributor and redistributor state (QEMU virt addresses)."""
    ctlr, typer = m.read32(GICD_BASE), m.read32(GICD_BASE + 0x4)
    nirq = min(((typer & 0x1F) + 1) * 32, 1020)
    g = {"ctlr": ctlr, "typer": typer, "nirq": nirq,
         "igroupr": m.read_words(GICD_BASE + 0x80, nirq // 32),
         "isenabler": m.read_words(GICD_BASE + 0x100, nirq // 32),
         "irouter": m.read_words(GICD_BASE + 0x6000 + 8 * 32, nirq - 32, "g"),
         "ipriorityr": m.read_words(GICD_BASE + 0x400, nirq // 4), "cpus": []}
    for base in frames_or_fail(lambda r: m.read64(r + 0x8)):  # v17
        g["cpus"].append({"typer": m.read64(base + 0x8), "igroupr0": m.read32(base + 0x10080),
                          "isenabler0": m.read32(base + 0x10100),
                          "ipriorityr": m.read_words(base + 0x10400, 8)})
    return g


def prio(words, irq):
    """Priority byte of irq from IPRIORITYR words (4 interrupts per word)."""
    return (words[irq // 4] >> (8 * (irq % 4))) & 0xFF


# ---------------------------------------------------------------- stage-2
def symbol(nm, elf, name):
    """Address of name in elf. A prebuilt symbol list next to the ELF
    (<elf without .elf>.nm, the output of nm) is used when present, so the
    try-it bundle needs no cross binutils."""
    listing = os.path.splitext(elf)[0] + ".nm"
    if os.path.exists(listing):
        with open(listing) as f:
            lines = f.read().splitlines()
    else:
        if not nm:
            raise SystemExit(f"no aarch64 nm and no {listing} for {elf}")
        lines = subprocess.check_output([nm, elf], text=True).splitlines()
    for line in lines:
        parts = line.split()
        if len(parts) == 3 and parts[2] == name:
            return int(parts[0], 16)
    raise SystemExit(f"symbol {name} not found in {elf}")


def rd64(mem, pa):
    off = pa - IMG_PA
    if off < 0 or off + 8 > len(mem):
        raise ValueError(f"PA {pa:#x} outside the dumped image")
    return struct.unpack_from("<Q", mem, off)[0]


def walk(mem, table_pa, level, ipa_base, leaves):
    for i in range(512):
        d = rd64(mem, table_pa + 8 * i)
        if not d & 1:
            continue
        ipa = ipa_base | (i << LEVEL_SHIFT[level])
        is_table = (d >> 1) & 1
        if level < 3 and is_table:
            walk(mem, d & 0x0000FFFFFFFFF000, level + 1, ipa, leaves)
            continue
        if level == 3 and not is_table:
            continue  # reserved encoding: not a valid mapping
        size = 1 << LEVEL_SHIFT[level]
        leaves.append({"ipa": ipa, "size": size, "pa": d & 0x0000FFFFFFFFF000 & ~(size - 1),
                       "memattr": (d >> 2) & 0xF, "s2ap": (d >> 6) & 3, "sh": (d >> 8) & 3,
                       "af": (d >> 10) & 1, "xn": (d >> 53) & 3})


def coalesce(leaves):
    out = []
    for leaf in sorted(leaves, key=lambda x: x["ipa"]):
        key = (leaf["memattr"], leaf["s2ap"], leaf["sh"], leaf["af"], leaf["xn"])
        if out and out[-1]["key"] == key and out[-1]["ipa"] + out[-1]["size"] == leaf["ipa"] \
                and out[-1]["pa"] + out[-1]["size"] == leaf["pa"]:
            out[-1]["size"] += leaf["size"]
        else:
            out.append(dict(leaf, key=key))
    for r in out:
        r.pop("key")
    return out


EL2_MAIR = {0: "Device-nGnRE", 1: "Normal WB"}  # HAVEN's MAIR_EL2 0xff04 (assumed)


def compare_el2(a, snap, parts):
    """v5: HAVEN's own EL2 stage-1 map against partition memory."""
    f, rep = [], {"ttbr": None, "ranges": [], "mair_assumed": "0xff04"}
    try:
        ttbr = rd64(snap["image"], symbol(a.nm, os.path.join(a.build, "haven.elf"), "hv_el2_ttbr"))
    except (SystemExit, ValueError):
        rep["note"] = "no hv_el2_ttbr in this build (EL2 translation not implemented)"
        print(f"EL2 map: {rep['note']}")
        return f, rep
    rep["ttbr"] = hex(ttbr)
    if ttbr == 0:
        rep["note"] = "EL2 translation off: HAVEN accesses all memory as Device"
        print(f"EL2 map: {rep['note']}")
        return f, rep
    leaves = []
    try:
        walk(snap["image"], ttbr & 0x0000FFFFFFFFF000, 1, 0, leaves)
    except ValueError as e:
        f.append(("EL2", "EL2 map drift", f"table outside HAVEN's image ({e})"))
        return f, rep
    for r in coalesce(leaves):
        attr = EL2_MAIR.get(r["memattr"] & 7, f"AttrIndx {r['memattr'] & 7}")
        x = {"va": hex(r["ipa"]), "pa": hex(r["pa"]), "size": hex(r["size"]), "type": attr,
             "xn": (r["xn"] >> 1) & 1, "readonly": (r["s2ap"] >> 1) & 1}
        rep["ranges"].append(x)
        print(f"  EL2 va={r['ipa']:#012x} pa={r['pa']:#012x} size={r['size']:#012x} {attr} xn={x['xn']}")
        if r["ipa"] != r["pa"]:
            f.append(("EL2", "EL2 map drift", f"VA {r['ipa']:#x} maps PA {r['pa']:#x} (identity expected)"))
        for pid, d in parts.items():
            for h in d["H"]:
                hpa, hsz, hattr = int(h["pa"], 16), int(h["size"], 16), h["memattr"]
                if r["pa"] < hpa + hsz and hpa < r["pa"] + r["size"]:
                    lo, hi = max(r["pa"], hpa), min(r["pa"] + r["size"], hpa + hsz)
                    if hattr & 0xC:  # stage-2 Normal memory
                        f.append((f"EL2 / partition {pid}", "partition memory mapped at EL2",
                                  f"PA {lo:#x}-{hi:#x} ({attr} at EL2)"))
                    else:
                        rep.setdefault("shared_device", []).append(
                            f"partition {pid} device PA {lo:#x}-{hi:#x} also mapped at EL2")
    print(f"EL2 map: {len(rep['ranges'])} range(s), TTBR0_EL2 {ttbr:#x}")
    for n in rep.get("shared_device", []):
        print(f"  EL2 observation: {n}")
    return f, rep


def compare_stage2(h, grants):
    f = []
    for want in grants:
        ipa, pa, size = (int(want[k], 16) for k in ("ipa", "pa", "size"))
        exp = EXPECT[want["attrs"]]
        cover = [r for r in h if r["ipa"] < ipa + size and r["ipa"] + r["size"] > ipa]
        got = sum(min(r["ipa"] + r["size"], ipa + size) - max(r["ipa"], ipa) for r in cover)
        if got < size:
            f.append((want["name"], "missing binding", f"{got:#x} of {size:#x} bytes mapped"))
        for r in cover:
            if r["ipa"] < ipa or r["ipa"] + r["size"] > ipa + size:
                f.append((want["name"], "extent drift", f"range {r['ipa']:#x}+{r['size']:#x} crosses grant"))
            if r["pa"] - r["ipa"] != pa - ipa:
                f.append((want["name"], "association drift", f"OA {r['pa']:#x} for IPA {r['ipa']:#x}"))
            for field, cls in (("s2ap", "access drift"), ("xn", "execute drift"),
                               ("memattr", "memory-type drift"), ("sh", "shareability drift")):
                if r[field] != exp[field]:
                    f.append((want["name"], cls, f"{field}={r[field]:#x} expected {exp[field]:#x}"))
            if r["af"] != 1:
                f.append((want["name"], "access-flag drift", "AF=0"))
    for r in h:
        if not any(int(w["ipa"], 16) <= r["ipa"] < int(w["ipa"], 16) + int(w["size"], 16) for w in grants):
            f.append(("(none)", "extra binding", f"IPA {r['ipa']:#x}+{r['size']:#x} not granted"))
    return f


def shared_ranges(grant_parts):
    """{(pa, size): {partition: writable}} for each physical range that at
    least two partitions grant as shared (format 1 `"shared": true`)."""
    out = {}
    for pid, regions in grant_parts.items():
        for r in regions:
            if r.get("shared"):
                out.setdefault((int(r["pa"], 16), int(r["size"], 16)), {})[str(pid)] = "W" in r["attrs"]
    return {k: v for k, v in out.items() if len(v) >= 2}


def compare_aliases(parts, grant_parts):
    """Cross-partition aliases in H (parts: partition -> leaves with pa, size,
    s2ap). An alias inside a range both partitions grant as shared is
    allowed; for every such range, H must give write permission to at most
    one partition, and to the one the grant names (W2c of
    docs/architecture/cockpit-demo.md)."""
    f = []
    shared = shared_ranges(grant_parts)

    def share_of(pa, size, pid):
        return next((k for k, who in shared.items()
                     if k[0] <= pa and pa + size <= k[0] + k[1] and str(pid) in who), None)

    items = [(str(p), r) for p, h in parts.items() for r in h]
    for i, (p1, r1) in enumerate(items):
        for p2, r2 in items[i + 1:]:
            a1, s1, a2, s2 = r1["pa"], r1["size"], r2["pa"], r2["size"]
            if p1 == p2 or not (a1 < a2 + s2 and a2 < a1 + s1):
                continue
            k = share_of(a1, s1, p1)
            if k is not None and k == share_of(a2, s2, p2):
                continue
            f.append(("*", "cross-partition alias", f"PA {max(a1, a2):#x} reachable from {p1} and {p2}"))
    for (pa, size), want in sorted(shared.items()):
        writers = sorted(str(p) for p, h in parts.items()
                         if any(r["pa"] < pa + size and pa < r["pa"] + r["size"] and r["s2ap"] & 2 for r in h))
        granted = sorted(p for p, w in want.items() if w)
        name = f"shared PA {pa:#x}"
        if len(writers) > 1:
            f.append((name, "shared writer drift", f"{len(writers)} writers in H: partitions {', '.join(writers)}"))
        elif writers != granted[:1] or len(granted) > 1:
            f.append((name, "shared writer drift", f"writer in H {writers[0] if writers else 'none'}, "
                      f"granted {', '.join(granted) or 'none'}"))
    return f


# ---------------------------------------------------------------- SMMU
def dt_smmu_coverage(dts):
    """From QEMU's device tree: SMMU phandles and the PCIe RID->SID map."""
    smmus = {}
    for m in re.finditer(r"smmuv3@([0-9a-f]+) \{(.*?)\n\t\};", dts, re.S):
        ph = re.search(r"phandle = <(0x[0-9a-f]+)>", m.group(2))
        if ph:
            smmus[int(ph.group(1), 16)] = int(m.group(1), 16)
    pcie_maps = []
    for m in re.finditer(r"pcie@[0-9a-f]+ \{(.*?)\n\t\};", dts, re.S):
        im = re.search(r"iommu-map = <(0x[0-9a-f]+) (0x[0-9a-f]+) (0x[0-9a-f]+) (0x[0-9a-f]+)>", m.group(1))
        if im:
            rid, ph, sid, length = (int(x, 16) for x in im.groups())
            pcie_maps.append({"rid_base": rid, "smmu": smmus.get(ph), "sid_base": sid, "length": length})
    mmio_with_iommu = len(re.findall(r"virtio_mmio@[0-9a-f]+ \{[^}]*iommus", dts))
    return pcie_maps, mmio_with_iommu


def virtio_platform(qtree):
    """(slot, function) -> iommu_platform for virtio PCI devices on bus 0. A
    virtio device without VIRTIO_F_ACCESS_PLATFORM does its DMA to physical
    addresses directly, outside any IOMMU (QEMU: iommu_platform=false)."""
    out = {}
    for m in re.finditer(r"dev: [\w-]+-pci, id \"[^\"]*\"\r?\n((?:(?!dev: [\w-]+-pci).)*)", qtree, re.S):
        a = re.search(r"addr = ([0-9a-f]{2})\.([0-7])", m.group(1))
        p = re.search(r"iommu_platform = (true|false)", m.group(1))
        if a and p:
            out[(int(a.group(1), 16), int(a.group(2)))] = p.group(1) == "true"
    return out


def dma_masters(snap, pcie_maps):
    masters = []
    platform = virtio_platform(snap["qtree"])
    for bus in snap["pci"]:
        for d in bus.get("devices", []):
            if d.get("class_info", {}).get("class") == 0x0600:  # host bridge
                continue
            rid = (bus["bus"] << 8) | (d["slot"] << 3) | d["function"]
            m = next((x for x in pcie_maps if x["rid_base"] <= rid < x["rid_base"] + x["length"]), None)
            ident = d.get("id", {})
            bypass = bus["bus"] == 0 and platform.get((d["slot"], d["function"])) is False
            masters.append({"device": d.get("qdev_id") or "pci-%04x:%04x" % (ident.get("vendor", 0), ident.get("device", 0)),
                            "bus": f"pci {bus['bus']:02x}:{d['slot']:02x}.{d['function']}",
                            "sid": None if m is None else rid - m["rid_base"] + m["sid_base"],
                            "behind_smmu": m is not None and not bypass, "virtio_bypass": bypass})
    # virtio-mmio transports that have a device plugged in
    for m in re.finditer(r"(?m)^( +)bus: virtio-mmio-bus\.(\d+)\r?\n\1  type virtio-mmio-bus\r?\n\1  dev: ([\w-]+)",
                         snap["qtree"]):
        masters.append({"device": m.group(3), "bus": f"virtio-mmio.{m.group(2)}", "sid": None,
                        "behind_smmu": False})
    return masters


def stream_table_reach(mem, ttb, parts):
    """Walk a stream's own stage-2 table; attribute it to the partition whose
    stage-2 map contains every physical range it maps (None if no single one)."""
    leaves = []
    walk(mem, ttb, 1, 0, leaves)
    reach = coalesce(leaves)
    owners = None
    for r in reach:
        own = {p for p, h in parts.items()
               if any(x["pa"] <= r["pa"] and r["pa"] + r["size"] <= x["pa"] + x["size"] for x in h)}
        owners = own if owners is None else owners & own
    owner = next(iter(owners)) if owners and len(owners) == 1 else None
    return reach, owner


def resolve_ttb(ttb, roots, mem, parts):
    """(partition or None, reach regions, kind) for a stream table base."""
    part = next((p for p, r in roots.items() if r == ttb), None)
    if part is not None:
        return part, parts.get(part, []), "partition table"
    try:
        reach, owner = stream_table_reach(mem, ttb, parts)
    except ValueError:
        return None, [], "table outside the dumped image"
    return owner, reach, "stream table"


def classify(master, snap, roots, parts):
    sm = snap["smmu"]
    if master.get("virtio_bypass"):
        return "unenforced", "virtio device without VIRTIO_F_ACCESS_PLATFORM: its DMA bypasses the SMMU"
    if not master["behind_smmu"]:
        return "unenforced", "no SMMU in the device's path"
    if not sm["cr0ack"] & 1:
        return ("denied", "SMMU disabled, GBPA.ABORT=1") if sm["gbpa"] & (1 << 20) else \
               ("bypassed", "SMMU disabled, GBPA bypass")
    sid, nstreams = master["sid"], 1 << (sm["strtab_cfg"] & 0x3F)
    if sid >= nstreams:
        return "denied", f"SID {sid} beyond the {nstreams}-entry stream table"
    w0, _, _, w3 = struct.unpack_from("<4Q", snap["stream_table"], sid * 64)
    if not w0 & 1:
        return "denied", "STE invalid"
    cfg = STE_CONFIG.get((w0 >> 1) & 7, "reserved")
    if cfg == "abort":
        return "denied", "STE abort"
    if cfg == "bypass":
        return "bypassed", "STE bypass"
    if cfg in ("stage-2", "stage-1+2"):
        ttb = w3 & 0x000FFFFFFFFFFFF0
        part, reach, kind = resolve_ttb(ttb, roots, snap["image"], parts)
        size = sum(r["size"] for r in reach)
        return (f"translated:{part}" if part is not None else "translated:unknown",
                f"STE {cfg}, S2TTB {ttb:#x} ({kind}, {size:#x} bytes)")
    return cfg, f"STE {cfg}"


def ranges(sids):
    """Compress a sorted list of integers into "a-b" ranges."""
    out, start, prev = [], None, None
    for x in sids:
        if start is None:
            start = prev = x
        elif x == prev + 1:
            prev = x
        else:
            out.append(f"{start}-{prev}" if start != prev else str(start))
            start = prev = x
    if start is not None:
        out.append(f"{start}-{prev}" if start != prev else str(start))
    return ", ".join(out)


def compare_smmu(snap, masters, expected, roots, parts):
    f, report = [], []
    sm = snap["smmu"]
    if bool(sm["cr0ack"] & 1) != expected.get("enabled", True):
        f.append(("SMMU", "SMMU enable drift", f"CR0ACK={sm['cr0ack']:#x}"))
    if (sm["cmdq_cons"] >> 24) & 0x7F or sm["gerror"] & 1:
        f.append(("SMMU", "SMMU command queue fault",
                  f"CMDQ_CONS={sm['cmdq_cons']:#x} GERROR={sm['gerror']:#x}"))
    streams = {int(k): v for k, v in expected.get("streams", {}).items()}
    allowed = set(expected.get("allowed_unenforced", []))
    for m in masters:
        state, why = classify(m, snap, roots, parts)
        report.append(dict(m, state=state, reason=why))
        if state == "unenforced":
            if m["device"] not in allowed:
                f.append((m["device"], "unenforced DMA master", f"{m['bus']}: {why}"))
            continue
        want = f"translated:{streams[m['sid']]['partition']}" if m["sid"] in streams else "denied"
        if state != want:
            f.append((m["device"], "DMA enforcement drift", f"{m['bus']} SID {m['sid']}: {state} ({why}), expected {want}"))
    if snap["smmu"]["cr0ack"] & 1:
        # Every stream table entry that lets DMA through must be granted.
        extra = []
        covered = {m["sid"] for m in masters if m.get("sid") is not None}
        devices_known = bool(snap.get("pci"))  # v16: empty in EL3 mode
        for sid in range(len(snap["stream_table"]) // 64):
            w0, _, _, w3 = struct.unpack_from("<4Q", snap["stream_table"], sid * 64)
            cfg = STE_CONFIG.get((w0 >> 1) & 7, "reserved") if w0 & 1 else "invalid"
            if cfg in ("abort", "invalid"):
                if sid in streams and sid not in covered:  # v16
                    want = streams[sid]["partition"]
                    if devices_known:
                        report.append({"device": "grant", "bus": "-", "sid": sid, "state": "withheld",
                                       "reason": f"entry {cfg}, no device on this stream "
                                                 "(HAVEN withholds an absent device's grant)"})
                    else:
                        f.append(("SMMU", "granted stream not translated",
                                  f"SID {sid}: entry {cfg}, granted to partition {want}"))
                continue
            if sid not in streams:
                extra.append(sid)
                continue
            # Granted and translated: compare what the device reaches through
            # the table its entry points to with the granted window.
            win = streams[sid].get("window")
            ttb = w3 & 0x000FFFFFFFFFFFF0
            part, reach, kind = resolve_ttb(ttb, roots, snap["image"], parts)
            if win and part is not None:
                f += compare_window(sid, streams[sid], part, reach, kind, parts)
            elif part is None and sid not in covered:  # v16
                f.append(("SMMU", "DMA enforcement drift",
                          f"SID {sid}: translated:unknown (S2TTB {ttb:#x}, {kind}), "
                          f"expected translated:{streams[sid]['partition']}"))
        if extra:
            f.append(("SMMU", "extra stream binding", f"{len(extra)} stream(s) not denied without a grant: SID {ranges(extra)}"))
    return f, report


def smmu_events(snap):
    """Events the SMMU wrote to its event queue (in HAVEN's image): what it
    stopped. Observations, not findings: a fault on a granted stream outside
    its window is enforcement working. HAVEN may already have consumed them
    (CONS); consumed entries stay in memory, so every entry written since
    the queue was set up is decoded while the ring has not wrapped, and the
    last full ring otherwise."""
    sm, out = snap["smmu"], []
    base = sm["evtq_base"] & 0x000FFFFFFFFFFFE0
    log2 = sm["evtq_base"] & 0x1F
    if not sm["cr0ack"] & (1 << 2) or not IMG_PA <= base < IMG_PA + IMG_SIZE:
        return out
    n, mask = 1 << log2, (2 << log2) - 1
    prod, cons = sm["evtq_prod"] & mask, sm["evtq_cons"] & mask
    count = prod if prod < n and not sm["evtq_prod"] & (1 << 31) else n
    for k in range(count):
        ptr = (prod - count + k) & mask
        w0, w1, w2, _ = struct.unpack_from("<4Q", snap["image"], base - IMG_PA + (ptr & (n - 1)) * 32)
        out.append({"id": w0 & 0xFF, "event": EVT_NAMES.get(w0 & 0xFF, f"event {w0 & 0xFF:#x}"),
                    "sid": w0 >> 32, "addr": w2, "write": not (w1 >> 35) & 1, "stage2": bool((w1 >> 39) & 1),
                    "consumed": ((prod - ptr) & mask) > ((prod - cons) & mask)})
    return out


def compare_window(sid, grant, part, reach, kind, parts):
    """A translated stream against its granted window. The window is in the
    owning partition's address space (IOVA = IPA), so each DMA mapping must
    lead to the physical address the partition's own stage-2 gives that IPA."""
    f, name = [], f"SID {sid}"
    lo, size = int(grant["window"]["ipa"], 16), int(grant["window"]["size"], 16)
    total = sum(r["size"] for r in reach)
    if any(r["ipa"] < lo or r["ipa"] + r["size"] > lo + size for r in reach):
        f.append((name, "DMA extent drift",
                  f"granted window {lo:#x}+{size:#x}, enforced reach ({kind}, partition {part}): {total:#x} bytes"))
    cover = sum(max(0, min(r["ipa"] + r["size"], lo + size) - max(r["ipa"], lo)) for r in reach)
    if cover < size:
        f.append((name, "DMA missing binding", f"{cover:#x} of {size:#x} window bytes mapped"))
    if kind != "stream table":
        return f
    want_ap = DMA_ACCESS[grant.get("access", "RW")]
    for r in reach:
        h = next((x for x in parts.get(part, [])
                  if x["ipa"] <= r["ipa"] and r["ipa"] + r["size"] <= x["ipa"] + x["size"]), None)
        if h is None or h["pa"] - h["ipa"] != r["pa"] - r["ipa"]:
            f.append((name, "DMA association drift",
                      f"IOVA {r['ipa']:#x} -> PA {r['pa']:#x}, partition {part} maps that IPA elsewhere"))
        if r["s2ap"] != want_ap:
            f.append((name, "DMA access drift", f"s2ap={r['s2ap']} expected {want_ap}"))
        if r["af"] != 1:
            f.append((name, "DMA access drift", "AF=0"))
    return f


# ---------------------------------------------------------------- GIC
VGIC_ENABLED_OFFSET = 40  # offsetof(struct hv_vgic, enabled), asserted in vgic.c


def image_u32(mem, nm, elf, name, default):
    """v14: a 32-bit constant HAVEN states in its image, or default for an
    image without the symbol (built before v14)."""
    try:
        addr = symbol(nm, elf, name)
    except SystemExit:
        return default
    return struct.unpack_from("<I", mem, addr - IMG_PA)[0]


def vgic_width(mem, nm, elf):
    """v14: interrupt IDs of the emulated GIC (hv_vgic_nr_irqs): 64 on
    qemu-virt, 352 on cix-p1; 64 without the symbol. Fail closed on a value
    vgic.h would reject."""
    n = image_u32(mem, nm, elf, "hv_vgic_nr_irqs", 64)
    if n % 32 or not 64 <= n <= 1024:
        raise SystemExit(f"hv_vgic_nr_irqs = {n}: not a multiple of 32 from 64 to 1024")
    return n


def read_vgic_enables(mem, nm, elf):
    """Per CPU, the emulated GIC's enable bits for all its INTIDs (v8; v14:
    the image's width, not 0-63 only), as one integer, or {}."""
    try:
        table = symbol(nm, elf, "by_cpu")
    except SystemExit:
        return {}
    words = vgic_width(mem, nm, elf) // 32
    out = {}
    for cpu in range(16):
        ptr = rd64(mem, table + 8 * cpu)
        if ptr:
            bits = 0
            for w in range(words):
                bits |= struct.unpack_from("<I", mem, ptr + VGIC_ENABLED_OFFSET + 4 * w - IMG_PA)[0] << (32 * w)
            out[cpu] = bits
    return out


def read_cpu_partitions(mem, nm, elf):
    """v10: HAVEN's partition per CPU (0 = none) for the NCPUS CPUs, or None."""
    try:
        table = symbol(nm, elf, "cpu_partition")
    except SystemExit:
        return None
    return [struct.unpack_from("<I", mem, table + 4 * c - IMG_PA)[0] for c in range(NCPUS)]


# v22 (docs/methodology/stage2/20261205-cpu-state): each CPU's lifecycle
# state, HV_CPU_STATE_* of include/haven/cpu_state.h (test_v22.py checks
# the numbers against that file).
CPU_STATE = {0: "off", 1: "setup", 2: "running", 3: "parked", 4: "guest-off", 5: "stopped", 6: "halted"}
_BY_NAME = {v: k for k, v in CPU_STATE.items()}
STATE_OFF, STATE_SETUP, STATE_RUNNING, STATE_PARKED, STATE_GUEST_OFF, STATE_STOPPED, STATE_HALTED = (
    _BY_NAME[n] for n in ("off", "setup", "running", "parked", "guest-off", "stopped", "halted"))
JUDGED_STATES = {STATE_OFF, STATE_PARKED, STATE_HALTED}


def read_cpu_states(mem, nm, elf):
    """v22: HAVEN's lifecycle state per CPU for the NCPUS CPUs, or None
    for an image without it."""
    try:
        table = symbol(nm, elf, "hv_cpu_lifecycle")
    except SystemExit:
        return None
    return [struct.unpack_from("<I", mem, table + 4 * c - IMG_PA)[0] for c in range(NCPUS)]


def state_name(v):
    return CPU_STATE.get(v, f"unknown ({v})")


def halted_not_granted(states, expected):
    """v22a: CPUs HAVEN halted that the grant gives to no partition (an
    observation, not a finding)."""
    if states is None:
        return []
    granted = {int(c) for c, p in expected.get("cpus", {}).items() if int(p)}
    return [c for c, st in enumerate(states) if st == STATE_HALTED and c not in granted]


def compare_states(states, served, expected):
    """v22 rules H and K. H: a CPU the grant gives to a partition that HAVEN
    has halted (hv_panic, an EL2 exception it cannot handle). K: HAVEN's
    state and partition table disagree: running with no partition, or a
    partition on a CPU that is off, parked or switched off by its guest
    (setting up with a partition is normal: the entry is set during
    set-up). states None: no finding."""
    if states is None:
        return []
    granted = {int(c) for c, p in expected.get("cpus", {}).items() if int(p)}
    f = []
    for c, st in enumerate(states):
        if c in granted and st == STATE_HALTED:
            f.append((f"CPU {c}", "CPU halted by HAVEN", "granted to a partition; HAVEN halted this CPU"))
        got = served[c] if served is not None and c < len(served) else None
        if got is None:
            continue
        if (st == STATE_RUNNING and got == 0) or (got != 0 and st in (STATE_OFF, STATE_PARKED, STATE_GUEST_OFF)):
            f.append((f"CPU {c}", "CPU state drift", f"state {state_name(st)}, partition table {got}"))
    return f


def read_ownership(mem, nm, elf):
    """v19: HAVEN's interrupt ownership table, or None for an image without
    it: {"ppis": {cpu: {intid: partition}}, "spis": {intid: (partition, cpu)}},
    entries with no owner left out."""
    try:
        ppi, spi, tgt = (symbol(nm, elf, n) for n in ("ppi_owner_map", "irq_owner_map", "irq_target_cpu_map"))
    except SystemExit:
        return None

    def u(addr):
        return struct.unpack_from("<I", mem, addr - IMG_PA)[0]
    ppis = {}
    for c in range(16):  # HV_MAX_PPI_CPU x HV_IRQ_NR_PPI
        row = {16 + i: u(ppi + 4 * (16 * c + i)) for i in range(16)}
        row = {k: v for k, v in row.items() if v}
        if row:
            ppis[c] = row
    # SPIs only: 1020 to 1023 are special INTIDs, not interrupts
    spis = {i: (u(spi + 4 * i), u(tgt + 4 * i)) for i in range(32, 1020) if u(spi + 4 * i)}
    return {"ppis": ppis, "spis": spis}


def granted_ppis(expected):
    """v19: {(cpu, intid): partition} of the PPIs the grant gives partitions."""
    cpu_part = {int(c): int(p) for c, p in expected.get("cpus", {}).items()}
    out = {}
    for key in ("ppis", "guest_enabled"):
        for c, irqs in expected.get(key, {}).items():
            for b in irqs:
                if 16 <= int(b) < 32 and cpu_part.get(int(c), 0):
                    out[(int(c), int(b))] = cpu_part[int(c)]
    return out


def held(got):
    return "no owner" if not got else f"partition {got}"


def compare_ownership(own, expected):
    """v19: HAVEN's ownership table against the grant's gic section."""
    f = []
    granted = granted_ppis(expected)
    for (c, b), p in sorted(granted.items()):
        got = own["ppis"].get(c, {}).get(b, 0)
        if got != p:
            f.append((f"CPU {c} PPI {b}", "missing interrupt binding",
                      f"HAVEN's ownership table holds {held(got)}, granted partition {p}"))
    f += [(f"CPU {c} PPI {b}", "interrupt ownership drift",
           f"HAVEN's ownership table gives it to partition {p}, not granted")
          for c, row in sorted(own["ppis"].items()) for b, p in sorted(row.items()) if (c, b) not in granted]
    spis = {int(k): v for k, v in expected.get("spis", {}).items() if int(v["partition"]) != 0}
    for irq, want in sorted(spis.items()):
        got = own["spis"].get(irq)
        if got is None or got[0] != int(want["partition"]):
            f.append((f"SPI {irq}", "missing interrupt binding",
                      f"HAVEN's ownership table holds {held(got and got[0])}, granted partition {want['partition']}"))
        elif got[1] != int(want["cpu"]):
            f.append((f"SPI {irq}", "interrupt routing drift",
                      f"HAVEN's ownership table targets CPU {got[1]}, granted CPU {want['cpu']}"))
    f += [(f"SPI {irq}", "interrupt ownership drift", f"HAVEN's ownership table gives it to partition {p}, not granted")
          for irq, (p, _) in sorted(own["spis"].items()) if irq not in spis]
    rep = {"ppis": {str(c): {str(b): p for b, p in row.items()} for c, row in own["ppis"].items()},
           "spis": {str(i): {"partition": p, "cpu": t} for i, (p, t) in own["spis"].items()}}
    return f, rep


VCPU_OFF = 1  # HV_VCPU_OFF


def vcpu_table_size(mem, nm, elf):
    """v14: entries of struct hv_psci_vcpus (hv_psci_max_vcpus); 4 without
    the symbol. Fail closed outside 1 to 16 (HAVEN's CPU limit)."""
    n = image_u32(mem, nm, elf, "hv_psci_max_vcpus", 4)
    if not 1 <= n <= 16:
        raise SystemExit(f"hv_psci_max_vcpus = {n}: not from 1 to 16")
    return n


def read_vcpus(mem, nm, elf):
    """v12: HAVEN's vCPU table of partition 1 (part_a_vcpus), or None.
    v14: count u32 at 0, mpidr u64[max] at 8, state u32[max] at 8 + 8 * max
    (asserted in psci.c), with max read from the image."""
    try:
        t = symbol(nm, elf, "part_a_vcpus")
    except SystemExit:
        return None
    size = vcpu_table_size(mem, nm, elf)
    state = 8 + 8 * size
    n = min(struct.unpack_from("<I", mem, t - IMG_PA)[0], size)
    return {"partition": 1, "count": n,
            "state": [struct.unpack_from("<I", mem, t + state + 4 * i - IMG_PA)[0] for i in range(n)]}


def compare_cpus(served, expected, vcpus=None, states=None):
    """v10: CPU assignment drift between gic.cpus and HAVEN's table.
    v12: an idle CPU in cpus_on_request is waiting for the guest while
    the partition's vCPU table still has a vCPU off. v22a: with HAVEN's
    lifecycle states, a drift names the CPU's state."""
    granted = {int(c): int(p) for c, p in expected.get("cpus", {}).items()}
    on_request = {int(c) for c in expected.get("cpus_on_request", [])}
    off = {}
    if vcpus:
        off[vcpus["partition"]] = sum(1 for s in vcpus["state"][:vcpus["count"]] if s == VCPU_OFF)
    f, rep = [], []

    def who(p):
        return f"partition {p}" if p else "no partition"
    for c, got in enumerate(served):
        want = granted.get(c, 0)
        row = {"cpu": c, "granted": want, "served": got}
        rep.append(row)
        if got == want:
            continue
        if got == 0 and c in on_request and want in off:
            if off[want] > 0:
                off[want] -= 1
                row["waiting"] = True
                continue
            f.append((f"CPU {c}", "CPU assignment drift", f"granted to {who(want)}, HAVEN runs {who(got)}"
                      f" (on request; no vCPU of partition {want} is off)"))
            continue
        state = f"; state {state_name(states[c])}" if states is not None and c < len(states) else ""
        f.append((f"CPU {c}", "CPU assignment drift", f"granted to {who(want)}, HAVEN runs {who(got)}{state}"))
    return f, rep


def compare_parked(g, expected, served, waiting_cpus=(), states=None):
    """v21 rule P (docs/methodology/stage2/20261203-readback-v21): on a CPU
    the grant gives to a partition, where HAVEN runs none and that is not
    waiting for the guest's CPU_ON, no PPI the grant lists for it (the
    partition's or HAVEN's own) may stay enabled. Returns (findings, report);
    served None: no finding, report None (the rule is skipped). v21a: the
    maintenance PPI is judged too. P fires only where compare_cpus reports
    the CPU's assignment drift: it says what that CPU kept enabled. v22:
    with HAVEN's states, the CPUs judged are those off, parked or halted
    (not setting up, switched off by the guest, or stopped with their
    partition), whatever the partition table says."""
    if served is None and states is None:
        return [], None
    cpu_part = {int(c): int(p) for c, p in expected.get("cpus", {}).items()}
    listed = {}
    for key in ("ppis", "haven_ppis"):
        for c, v in expected.get(key, {}).items():
            listed.setdefault(int(c), set()).update(v)
    maint = expected.get("maintenance_ppi")  # v21a
    if maint is not None:
        for c in cpu_part:
            listed.setdefault(c, set()).add(int(maint))
    f, rep = [], []
    for i, cpu in enumerate(g["cpus"]):
        if not cpu_part.get(i):
            continue
        if states is not None:
            # a CPU waiting for the guest's CPU_ON (cpus_on_request, v12,
            # as compare_cpus decides it) is not judged, whatever its state
            if i >= len(states) or states[i] not in JUDGED_STATES or i in waiting_cpus:
                continue
        elif i >= len(served) or served[i] != 0 or i in waiting_cpus:
            continue
        on = [b for b in sorted(listed.get(i, set())) if (cpu["isenabler0"] >> b) & 1]
        rep.append({"cpu": i, "granted": cpu_part[i], "enabled": on})
        for b in on:
            f.append((f"CPU {i} PPI {b}", "stale interrupt binding", "enabled on a CPU that runs no partition"))
    return f, rep


def drop_missing_on(findings, cpus):
    """v21a: on a CPU rule P judges (one that runs no partition), a
    disabled granted PPI is the state wanted, not a missing binding: drop
    compare_gic's "missing interrupt binding" findings there."""
    def cpu_of(subject):
        parts = subject.split()
        return int(parts[1]) if len(parts) >= 2 and parts[0] == "CPU" and parts[1].isdigit() else None
    return [x for x in findings if not (x[1] == "missing interrupt binding" and cpu_of(x[0]) in cpus)]


def compare_gic(g, expected, model=None, groups_visible=True, waiting_cpus=None):
    """Interrupt ownership as enforced by the GIC against the grant: every
    enabled SPI must be granted, routed (affinity, not 1-of-N) to the granted
    CPU of the granted partition, in Group 1 Non-secure; per CPU, only
    granted PPIs may be enabled. SGIs (0-15) are not restricted by HAVEN."""
    f, report = [], {"spis": [], "cpus": []}
    # GICD_CTLR as seen by a Non-secure access: with DS=1 (one security
    # state) ARE is bit 4 and EnableGrp1 bit 1; with two security states the
    # Non-secure view has ARE_NS at bit 4 and EnableGrp1A at bit 1.
    if not g["ctlr"] & (1 << 4) or not g["ctlr"] & (1 << 1):
        f.append(("GIC", "GIC distributor drift", f"GICD_CTLR={g['ctlr']:#x} (affinity routing and Group 1 expected)"))
    cpu_part = {int(c): p for c, p in expected.get("cpus", {}).items()}
    aff_cpu = {cpu["typer"] >> 32: i for i, cpu in enumerate(g["cpus"])}
    spis = {int(k): v for k, v in expected.get("spis", {}).items()}
    lazy = {int(c): set(v) for c, v in expected.get("guest_enabled", {}).items()}  # v8
    model = model or {}
    waiting_cpus = waiting_cpus or set()  # v12: CPUs waiting for the guest's CPU_ON
    report["guest_enabled"] = []
    report["waiting_ppis"] = []

    def lazy_check(cpu, irq, hw_on):
        """v8: an interrupt enabled on the guest's request. Returns True if
        it was judged here (the caller skips its own enable rule)."""
        if irq not in lazy.get(cpu, set()) or cpu not in model:
            return False
        asked = (model[cpu] >> irq) & 1
        name = f"SPI {irq}" if irq >= 32 else f"CPU {cpu} PPI {irq}"
        report["guest_enabled"].append({"irq": irq, "cpu": cpu, "guest": asked, "gic": hw_on})
        if asked and not hw_on:
            f.append((name, "missing interrupt binding", "enabled by the guest, disabled in the GIC"))
        elif hw_on and not asked:
            f.append((name, "interrupt enable drift", "enabled in the GIC, never enabled by the guest"))
        return True
    extra = []
    for irq in range(32, g["nirq"]):
        en = (g["isenabler"][irq // 32] >> (irq % 32)) & 1
        grp1 = (g["igroupr"][irq // 32] >> (irq % 32)) & 1
        rt = g["irouter"][irq - 32]
        if not en and irq not in spis:
            continue
        irm = (rt >> 31) & 1
        aff = (rt & 0xFFFFFF) | ((rt >> 32) & 0xFF) << 24
        cpu = None if irm else aff_cpu.get(aff)
        state = {"irq": irq, "enabled": en, "group1": grp1, "irouter": hex(rt),
                 "cpu": "any (1-of-N)" if irm else cpu}
        report["spis"].append(state)
        if irq not in spis:
            extra.append(irq)
            continue
        want = spis[irq]
        name = f"SPI {irq}"
        waiting = lazy_check(want["cpu"], irq, en) and not en
        if not en and not waiting:
            f.append((name, "missing interrupt binding", "granted but disabled"))
        # v12a: routing and group are checked even when the SPI is disabled or waiting
        if want["partition"] == 0:  # HAVEN's own interrupt: CPU only
            if irm or cpu != want["cpu"]:
                f.append((name, "interrupt routing drift", f"HAVEN interrupt routed to CPU {state['cpu']}, granted CPU {want['cpu']}"))
        elif irm:
            f.append((name, "interrupt routing drift", f"1-of-N routing: may reach any CPU, granted CPU {want['cpu']}"))
        elif cpu is None or cpu_part.get(cpu) != want["partition"]:
            f.append((name, "interrupt routing drift",
                      f"routed to CPU {cpu} (partition {cpu_part.get(cpu)}), granted partition {want['partition']}"))
        elif cpu != want["cpu"]:
            f.append((name, "interrupt routing drift", f"routed to CPU {cpu}, granted CPU {want['cpu']}"))
        if not grp1 and groups_visible:  # v11: with two security states the Non-secure view reads groups as 0
            f.append((name, "interrupt group drift", "Group 0 (expected Group 1 Non-secure)"))
    if extra:
        f.append(("GIC", "interrupt enable drift", f"{len(extra)} SPI(s) enabled without a grant: {ranges(extra)}"))
    ppis = {int(c): set(v) for c, v in expected.get("ppis", {}).items()}
    hppis = {int(c): set(v) for c, v in expected.get("haven_ppis", {}).items()}  # v6
    maint = expected.get("maintenance_ppi")  # v18
    report["maintenance_off"] = []
    for i, cpu in enumerate(g["cpus"]):
        en = [b for b in range(16, 32) if (cpu["isenabler0"] >> b) & 1]
        report["cpus"].append({"cpu": i, "affinity": hex(cpu["typer"] >> 32), "ppis_enabled": en,
                               "sgis_enabled": [b for b in range(16) if (cpu["isenabler0"] >> b) & 1]})
        if maint is not None and maint not in en and int(cpu_part.get(i, 0)) != 0:
            report["maintenance_off"].append(i)  # v18: an observation
        bad = [b for b in en if b not in ppis.get(i, set()) | hppis.get(i, set()) and b != maint]
        if bad:
            f.append((f"CPU {i} PPIs", "interrupt enable drift", f"enabled without a grant: {ranges(bad)}"))
        for b in sorted(ppis.get(i, set()) | hppis.get(i, set())):  # v4 RB2, v6
            if lazy_check(i, b, b in en):
                continue
            if b not in en and i in waiting_cpus:  # v12
                report["waiting_ppis"].append({"cpu": i, "irq": b})
            elif b not in en:
                f.append((f"CPU {i} PPI {b}", "missing interrupt binding", "granted but disabled"))
    pr = expected.get("priority")
    if pr and "ipriorityr" in g:  # v4: priorities of granted interrupts
        want_h, want_p = int(str(pr["haven"]), 0), int(str(pr["partition"]), 0)
        report["priorities"] = []
        for irq, want in sorted(spis.items()):
            if not (g["isenabler"][irq // 32] >> (irq % 32)) & 1:
                continue  # v7, RB3: already a missing binding
            got = prio(g["ipriorityr"], irq)
            exp = want_h if want["partition"] == 0 else want_p
            report["priorities"].append({"irq": irq, "priority": hex(got), "expected": hex(exp)})
            if got != exp:
                why = " (outranks HAVEN)" if want["partition"] != 0 and got <= want_h else ""
                f.append((f"SPI {irq}", "interrupt priority drift", f"priority {got:#x}, granted {exp:#x}{why}"))
        for i, cpu in enumerate(g["cpus"]):
            mine = hppis.get(i, set()) | ({maint} if maint is not None else set())  # v18
            for b in sorted(ppis.get(i, set()) | mine):
                if not (cpu["isenabler0"] >> b) & 1:
                    continue  # v7, RB3: already a missing binding; v18: maint may be off
                got = prio(cpu["ipriorityr"], b)
                exp = want_h if b in mine else want_p
                report["priorities"].append({"irq": b, "cpu": i, "priority": hex(got), "expected": hex(exp)})
                if got != exp:
                    why = " (outranks HAVEN)" if exp == want_p and got <= want_h else ""
                    f.append((f"CPU {i} PPI {b}", "interrupt priority drift",
                              f"priority {got:#x}, granted {exp:#x}{why}"))
    return f, report


# ---------------------------------------------------------------- main
VTTBR_BADDR = 0x0000FFFFFFFFFFFE  # bits 47:1 (bit 0 is CnP)
HCR_VM = 1


def compare_cpu_stage2(regs, roots, expected, waiting=()):
    """v15: each CPU's VTTBR_EL2 and HCR_EL2.VM against the grant's gic.cpus
    and the partitions' stage-2 roots. A CPU granted to no partition, or a
    cpus_on_request CPU still waiting, gives no finding while VM is clear."""
    granted = {int(c): int(p) for c, p in expected.get("cpus", {}).items()}
    owner = {r: p for p, r in roots.items() if r}
    f, rep = [], []
    for c in sorted(regs):
        vttbr, hcr = regs[c]["VTTBR_EL2"], regs[c]["HCR_EL2"]
        base, vm = vttbr & VTTBR_BADDR, bool(hcr & HCR_VM)
        runs = owner.get(base)
        want = granted.get(c, 0)
        rep.append({"cpu": c, "granted": want, "vttbr": f"{vttbr:#x}", "vm": vm, "tables_of": runs})
        if not want or c in waiting:
            if vm:
                rep[-1]["note"] = "stage 2 on, no partition granted" if not want else "stage 2 on while waiting"
            continue
        if not vm:
            f.append((f"CPU {c}", "CPU stage-2 drift", f"granted to partition {want}, stage 2 is off (HCR_EL2.VM clear)"))
        elif runs is None:
            f.append((f"CPU {c}", "CPU stage-2 drift",
                      f"granted to partition {want}, VTTBR_EL2 base {base:#x} is no partition's root"))
        elif runs != want:
            f.append((f"CPU {c}", "CPU stage-2 drift",
                      f"granted to partition {want}, runs partition {runs}'s stage-2 tables"))
    return f, rep


# ---------------------------------------------------------------- v20
# Rule T: HCR_EL2 bits every CPU that runs a partition must have set, an
# isolation policy of read-back's own (docs/methodology/stage2/
# 20261201-readback-v20/README.md), not HAVEN's HCR_HAVEN_DEFAULT.
HCR_TRAPS = (("IMO", 4), ("FMO", 3), ("AMO", 5), ("TSC", 19))
SMMU_MAX_STREAMS = 256  # smmu_v3.c


def el3_cpu_regs(snap):
    """v20: {cpu: {VTTBR_EL2, HCR_EL2}} for the CPU BL31's timer
    interrupted (the EL3 dump's registers), or {}."""
    s, cpu = snap.get("el3_sysregs") or {}, snap.get("el3_cpu")
    if cpu is None or not s:
        return {}
    return {cpu: {k: s[k] for k in CPU_SYSREGS if k in s}}


def granted_running(expected, regs, waiting=()):
    """CPUs of regs granted to a partition and not waiting, with the partition."""
    granted = {int(c): int(p) for c, p in expected.get("cpus", {}).items()}
    return {c: granted[c] for c in sorted(regs) if granted.get(c) and c not in waiting}


def compare_cpu_traps(regs, expected, waiting=()):
    """v20 rule T: each granted, running CPU's HCR_EL2 has IMO, FMO, AMO and
    TSC set (VM is v15's). Returns findings, the report, and an
    observation when the granted CPUs' values differ (None otherwise)."""
    f, rep = [], []
    for c, want in granted_running(expected, regs, waiting).items():
        if "HCR_EL2" not in regs[c]:
            continue
        hcr = regs[c]["HCR_EL2"]
        clear = [n for n, bit in HCR_TRAPS if not (hcr >> bit) & 1]
        rep.append({"cpu": c, "granted": want, "hcr": f"{hcr:#x}", "clear": clear})
        f += [(f"CPU {c}", "CPU trap drift", f"HCR_EL2.{n} clear, granted to partition {want}") for n in clear]
    note = None
    if len({x["hcr"] for x in rep}) > 1:
        note = "granted CPUs' HCR_EL2 differ: " + ", ".join(f"CPU {x['cpu']} {x['hcr']}" for x in rep)
    return f, rep, note


def read_ste_vmids(mem, nm, elf):
    """v20: (HAVEN's VMID for each stream (smmu.ste_vmid, 0 = none), None),
    found through the pointer hv_smmu_ste_vmid; or (None, why) when the
    image has no such symbol or the pointer leads outside the image."""
    try:
        ptr = symbol(nm, elf, "hv_smmu_ste_vmid")
    except SystemExit:
        return None, "HAVEN's stream VMIDs not in this image"
    p = rd64(mem, ptr)
    if not IMG_PA <= p <= IMG_PA + len(mem) - 2 * SMMU_MAX_STREAMS:
        return None, f"hv_smmu_ste_vmid points outside HAVEN's image ({p:#x})"
    return list(struct.unpack_from(f"<{SMMU_MAX_STREAMS}H", mem, p - IMG_PA)), None


def cpu_vmids(regs, expected, waiting=()):
    """v20: {cpu: VMID} from VTTBR_EL2 bits 63:48 of the granted, running CPUs."""
    return {c: (regs[c]["VTTBR_EL2"] >> 48) & 0xFFFF
            for c in granted_running(expected, regs, waiting) if "VTTBR_EL2" in regs[c]}


def compare_dma_vmids(table, haven, vmids):
    """v20 rules S1 and S2 over every valid stage-2 or stage-1+2 STE: its
    S2VMID is the one HAVEN records (S1; skipped when haven is None), is no
    CPU's VMID, and is not shared by two stage-2 tables (S2)."""
    f, rep, users = [], [], {}
    for sid in range(len(table) // 64):
        w0, _, w2, w3 = struct.unpack_from("<4Q", table, sid * 64)
        cfg = STE_CONFIG.get((w0 >> 1) & 7) if w0 & 1 else None
        if cfg not in ("stage-2", "stage-1+2"):
            continue
        vmid, ttb = w2 & 0xFFFF, w3 & 0x000FFFFFFFFFFFF0
        known = None if haven is None else (haven[sid] if sid < len(haven) else 0)
        rep.append({"sid": sid, "s2vmid": f"{vmid:#x}", "s2ttb": f"{ttb:#x}",
                    "haven": None if known is None else f"{known:#x}"})
        if known == 0:
            f.append((f"SID {sid}", "DMA VMID drift", f"S2VMID {vmid:#x}, HAVEN records none"))
        elif known is not None and known != vmid:
            f.append((f"SID {sid}", "DMA VMID drift", f"S2VMID {vmid:#x}, HAVEN invalidates {known:#x}"))
        f += [(f"SID {sid}", "DMA VMID shared", f"S2VMID {vmid:#x} is CPU {c}'s VMID")
              for c, v in vmids.items() if v == vmid]
        users.setdefault(vmid, []).append((sid, ttb))
    for vmid, us in sorted(users.items()):
        tables = {t for _, t in us}
        if len(tables) > 1:
            f.append((f"SIDs {', '.join(str(s) for s, _ in us)}", "DMA VMID shared",
                      f"S2VMID {vmid:#x} with {len(tables)} stage-2 tables"))
    return f, rep


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("build")
    ap.add_argument("grant")
    ap.add_argument("out")
    ap.add_argument("--cpu", default="cortex-a72")
    ap.add_argument("--nm", default=shutil.which("aarch64-unknown-linux-gnu-nm") or shutil.which("aarch64-linux-gnu-nm"))
    ap.add_argument("--wait", type=float, default=15)
    ap.add_argument("--device", action="append", default=[])
    ap.add_argument("--smmu-stage", default="nested", choices=["nested", "1", "2"])
    ap.add_argument("--marker", default=MARKER, help="UART line after which the memory is read")
    ap.add_argument("--guest-a", help="file loaded at partition A's base instead of BUILD/guest_a.bin")
    ap.add_argument("--load", action="append", default=[], type=parse_load, metavar="FILE@ADDR",
                    help="extra file at a physical address (repeatable)")
    ap.add_argument("--break", dest="break_at", type=lambda x: int(x, 0), metavar="ADDR",
                    help="read when a CPU reaches this instruction address (v9; QEMU GDB stub)")
    ap.add_argument("--haven-uart", action="store_true",
                    help="second -serial for HAVEN_CONSOLE_UART=1 builds, into haven-uart.log (v13)")
    ap.add_argument("--tfa", metavar="DIR", help="boot HAVEN under TF-A from DIR (bl1.bin, bl2.bin, bl31.bin) (v11)")
    ap.add_argument("--el3", action="store_true", help="read the EL3 read-back dump instead of the monitor (v11)")
    ap.add_argument("--platform", default="qemu-virt", choices=sorted(platforms.PLATFORMS),
                    help="the platform's addresses (v17)")
    ap.add_argument("--dump", metavar="FILE", help="read a saved EL3 dump (RB lines); boots nothing (v17)")
    a = ap.parse_args()
    if a.dump and (a.tfa or a.el3):
        ap.error("--dump reads a saved dump: no --tfa or --el3")
    if a.platform != "qemu-virt" and not a.dump:
        ap.error(f"--platform {a.platform} has no QEMU machine: use --dump")
    use_platform(a.platform)
    if a.el3 and not a.tfa:
        ap.error("--el3 needs --tfa")
    if a.haven_uart and a.tfa:  # v13: with TrustZone the second PL011 is Secure world's
        ap.error("--haven-uart cannot be used with --tfa")
    if a.tfa:
        a.tfa = os.path.abspath(a.tfa)
    os.makedirs(a.out, exist_ok=True)
    grant = grant_file.load(a.grant)  # format 1 or 2 (FF-A vocabulary)
    try:
        if a.dump:  # v17: a dump captured elsewhere, by any channel
            snap = el3_snapshot(open(a.dump, errors="replace").read())
        else:
            snap = capture(a, a.out)
    except ProbeFailure as e:
        json.dump({"cpu": a.cpu, "findings": [], "probe_failure": str(e)},
                  open(os.path.join(a.out, "readback.json"), "w"), indent=1)
        print(f"probe failure: {e}")
        return 2
    if snap is None or len(snap.get("image", b"")) != IMG_SIZE:
        print("probe failure: QEMU exited before the memory could be read")
        return 2
    print(f"read at: {snap['trigger']}")
    for name, value in snap.get("el3_sysregs", {}).items():  # v11: the interrupted CPU, as BL31 saw it
        print(f"  EL3 saw {name} = {value:#018x}")
    roots_pa = symbol(a.nm, os.path.join(a.build, "haven.elf"), "pt_roots")
    findings, report = [], {"cpu": a.cpu, "trigger": snap["trigger"], "partitions": {}}
    idle = set()  # cpus_on_request CPUs still waiting (v12); set in the GIC part
    roots = {}
    for pid, grants in grant["partitions"].items():
        root = rd64(snap["image"], roots_pa + 8 * int(pid))
        roots[int(pid)] = root
        leaves = []
        try:  # v4, RB1: no usable root means HAVEN stopped before stage-2 setup
            if root == 0:
                raise ValueError("root is zero")
            walk(snap["image"], root, 1, 0, leaves)
        except ValueError as e:
            msg = f"HAVEN halted before stage-2 setup: partition {pid} root {root:#x} ({e})"
            report.update({"findings": [], "probe_failure": msg})
            json.dump(report, open(os.path.join(a.out, "readback.json"), "w"), indent=1)
            print(f"probe failure: {msg}")
            return 2
        h = coalesce(leaves)
        f = compare_stage2(h, grants)
        findings += f
        report["partitions"][pid] = {"root": hex(root), "H": [{k: hex(v) if k in ("ipa", "pa", "size") else v
                                                               for k, v in r.items()} for r in h]}
        print(f"partition {pid} root={root:#x}")
        for r in h:
            print(f"  H ipa={r['ipa']:#011x} pa={r['pa']:#011x} size={r['size']:#010x} s2ap={r['s2ap']} "
                  f"memattr={r['memattr']:#x} sh={r['sh']} xn=0b{r['xn']:02b} af={r['af']}")
    el2_findings, report["el2"] = compare_el2(a, snap, report["partitions"])
    findings += el2_findings
    parts_h = {p: [{"pa": int(x["pa"], 16), "size": int(x["size"], 16), "s2ap": x["s2ap"]} for x in d["H"]]
               for p, d in report["partitions"].items()}
    findings += compare_aliases(parts_h, grant["partitions"])
    if "smmu" in grant:
        if a.dump:  # v17: no QEMU to describe the machine; no DMA-master list (v16 covers granted streams)
            pcie_maps, mmio_with_iommu = [], "n/a (dump)"
        else:
            pcie_maps, mmio_with_iommu = dt_smmu_coverage(device_tree(a.build, a.cpu, a.device, a.out, a.smmu_stage))
        masters = dma_masters(snap, pcie_maps)
        parts = {int(p): [{k: int(x[k], 16) for k in ("ipa", "pa", "size")} for x in d["H"]]
                 for p, d in report["partitions"].items()}
        f, rep = compare_smmu(snap, masters, grant["smmu"], roots, parts)
        findings += f
        report["smmu_events"] = smmu_events(snap)
        sm = snap["smmu"]
        report["smmu"] = {k: hex(v) for k, v in sm.items()}
        report["dma_masters"] = rep
        print(f"SMMU enabled={bool(sm['cr0ack'] & 1)} GBPA={sm['gbpa']:#x} "
              f"stream table {sm['strtab_base'] & 0x000FFFFFFFFFFFC0:#x}, {1 << (sm['strtab_cfg'] & 0x3F)} entries; "
              f"virtio-mmio nodes behind an SMMU in the device tree: {mmio_with_iommu}")
        print(f"SMMU IDR0={sm['idr0']:#x} (S2P={sm['idr0'] & 1}) CMDQ_BASE={sm['cmdq_base']:#x} "
              f"PROD={sm['cmdq_prod']:#x} CONS={sm['cmdq_cons']:#x} GERROR={sm['gerror']:#x}")
        for m in rep:
            print(f"  DMA {m['device']:<22} {m['bus']:<16} SID={m['sid']} -> {m['state']} ({m['reason']})")
        evs = report["smmu_events"]
        print(f"SMMU event queue: {len(evs)} event(s), {sum(e['consumed'] for e in evs)} consumed by HAVEN")
        for e in sorted({(e['event'], e['sid'], e['addr'] & ~0xFFF, e['write']) for e in evs}):
            n = sum(1 for x in evs if (x['event'], x['sid'], x['addr'] & ~0xFFF, x['write']) == e)
            print(f"  EVENT {e[0]} SID {e[1]} page {e[2]:#x} {'write' if e[3] else 'read'} x{n}")
    if "gic" in grant:
        model = read_vgic_enables(snap["image"], a.nm, os.path.join(a.build, "haven.elf"))
        groups_visible = not (a.tfa and not a.el3)  # v11
        served = read_cpu_partitions(snap["image"], a.nm, os.path.join(a.build, "haven.elf"))  # v10
        vcpus = read_vcpus(snap["image"], a.nm, os.path.join(a.build, "haven.elf"))  # v12
        states = read_cpu_states(snap["image"], a.nm, os.path.join(a.build, "haven.elf"))  # v22
        cpu_f, cpu_rep = compare_cpus(served, grant["gic"], vcpus, states) if served is not None else ([], [])
        idle = {x["cpu"] for x in cpu_rep if x.get("waiting")}
        f, rep = compare_gic(snap["gic"], grant["gic"], model, groups_visible, idle)
        rep["groups_visible"] = groups_visible
        report["cpu_states"] = None if states is None else [state_name(x) for x in states]
        if states is None:
            print("  HAVEN's CPU states not in this image (observation; v22 rules H and K skipped, P as v21)")
        else:
            print("  HAVEN's CPU states: " + ", ".join(f"CPU {c} {state_name(x)}" for c, x in enumerate(states)))
        p_f, report["parked"] = compare_parked(snap["gic"], grant["gic"], served, idle, states)  # v21, v22
        f = drop_missing_on(f, {x["cpu"] for x in report["parked"] or []}) + p_f  # v21a
        f += compare_states(states, served, grant["gic"])  # v22
        for c in halted_not_granted(states, grant["gic"]):  # v22a
            print(f"  CPU {c}: halted by HAVEN, granted to no partition (observation)")
        if report["parked"] is None:
            print("  HAVEN's partition table not in this image (observation; v21 rule P skipped)")
        own = read_ownership(snap["image"], a.nm, os.path.join(a.build, "haven.elf"))  # v19
        if own is None:
            report["ownership"] = None
            print("  HAVEN's interrupt ownership table not in this image (observation; v19 rule skipped)")
        else:
            of, report["ownership"] = compare_ownership(own, grant["gic"])
            f += of
            print("  HAVEN's ownership table: PPIs " + (", ".join(
                f"CPU {c}: {sorted(r)}" for c, r in sorted(own["ppis"].items())) or "none")
                + "; SPIs " + (", ".join(f"{i} -> partition {p}, CPU {t}" for i, (p, t) in sorted(own["spis"].items()))
                               or "none"))
        if not groups_visible:
            print("  interrupt groups not observable: two security states, Non-secure monitor view (use --el3)")
        findings += f
        report["gic"] = rep
        g = snap["gic"]
        print(f"GIC GICD_CTLR={g['ctlr']:#x}, {g['nirq']} INTIDs; enabled SPIs:")
        for x in rep["spis"]:
            print(f"  SPI {x['irq']}: enabled={x['enabled']} group1={x['group1']} -> CPU {x['cpu']} (IROUTER {x['irouter']})")
        for c in rep["cpus"]:
            print(f"  CPU {c['cpu']} (affinity {c['affinity']}): PPIs enabled {c['ppis_enabled'] or 'none'}")
        for x in rep.get("guest_enabled", []):
            state = "waiting for the guest" if not x["guest"] and not x["gic"] else f"guest {x['guest']}, GIC {int(bool(x['gic']))}"
            print(f"  guest-enabled INTID {x['irq']} on CPU {x['cpu']}: {state}")
        for x in rep.get("waiting_ppis", []):
            print(f"  CPU {x['cpu']} PPI {x['irq']}: off, CPU waiting for the guest")
        for c in rep.get("maintenance_off", []):
            print(f"  CPU {c}: maintenance PPI off (observation: an interrupt waiting for a list register would wait for ever)")
        for x in rep.get("priorities", []):
            where = f"CPU {x['cpu']} PPI" if "cpu" in x else "SPI"
            print(f"  {where} {x['irq']}: priority {x['priority']} (granted {x['expected']})")
        if served is not None and "cpus" in grant["gic"]:
            findings += cpu_f
            report["cpu_assignment"] = cpu_rep
            report["vcpus"] = vcpus
            for x in cpu_rep:
                note = " (waiting for the guest)" if x.get("waiting") else ""
                print(f"  CPU {x['cpu']}: granted to partition {x['granted']}, HAVEN runs partition {x['served']}{note}")
        if "cpus" in grant["gic"] and "cpu_sysregs" in snap:  # v15
            s2_f, s2_rep = compare_cpu_stage2(snap["cpu_sysregs"], roots, grant["gic"], idle)
            findings += s2_f
            report["cpu_stage2"] = s2_rep
            for x in s2_rep:
                tables = f"partition {x['tables_of']}'s tables" if x["tables_of"] else "no partition's tables"
                print(f"  CPU {x['cpu']}: VTTBR_EL2 {x['vttbr']}, stage 2 {'on' if x['vm'] else 'off'}, {tables}"
                      + (f" ({x['note']})" if x.get("note") else ""))
        elif "cpu_sysregs_error" in snap:
            print(f"  CPU stage-2 registers not read: {snap['cpu_sysregs_error']}")
            report["cpu_stage2_error"] = snap["cpu_sysregs_error"]
    # v20: M6 has every CPU's registers, M7 the interrupted CPU's
    regs = snap.get("cpu_sysregs") or el3_cpu_regs(snap)
    gic_grant = grant.get("gic", {})
    if regs and "cpus" in gic_grant:
        t_f, report["cpu_traps"], note = compare_cpu_traps(regs, gic_grant, idle)
        findings += t_f
        for x in report["cpu_traps"]:
            print(f"  CPU {x['cpu']}: HCR_EL2 {x['hcr']}, "
                  + (", ".join(x["clear"]) + " clear" if x["clear"] else "IMO FMO AMO TSC set"))
        if note:
            report["cpu_traps_note"] = note
            print(f"  {note} (observation)")
    if "smmu" in grant and snap.get("stream_table"):
        haven_v, why = read_ste_vmids(snap["image"], a.nm, os.path.join(a.build, "haven.elf"))
        vmids = cpu_vmids(regs, gic_grant, idle) if regs else {}
        v_f, report["dma_vmids"] = compare_dma_vmids(snap["stream_table"], haven_v, vmids)
        findings += v_f
        if why:
            report["dma_vmids_note"] = why + " (v20 rule S1 skipped)"
            print(f"  {why} (observation; v20 rule S1 skipped)")
        for x in report["dma_vmids"]:
            print(f"  SID {x['sid']}: S2VMID {x['s2vmid']}, HAVEN records {x['haven']}, S2TTB {x['s2ttb']}")
        print("  CPU VMIDs: " + (", ".join(f"CPU {c} {v:#x}" for c, v in vmids.items()) or "none read"))
    report["findings"] = findings
    json.dump(report, open(os.path.join(a.out, "readback.json"), "w"), indent=1)
    for name, cls, detail in findings:
        print(f"  FINDING {name}: {cls} ({detail})")
    print("RESULT", "enforced state matches the grant" if not findings else f"{len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
