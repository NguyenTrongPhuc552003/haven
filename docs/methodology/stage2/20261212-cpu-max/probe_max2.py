#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows Z1 and Z2 of README.md: where each vCPU is when Linux stops on
`-cpu max,pauth=off`.

Usage: probe_max2.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT CPU RUNS
As probe_max.py (same build, same unhandled-exception probe), but QEMU's
monitor is on a socket; 30 s and 32 s after the start, `info registers -a`
gives each CPU's PC and exception level. Prints them with the UART's last
lines.
"""
import importlib.util
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("probe_max", os.path.join(HERE, "probe_max.py"))
pm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pm)
run_n = pm.run_n


def hmp(path, cmd):
    s = socket.socket(socket.AF_UNIX)
    s.connect(path)
    s.settimeout(5)
    buf = b""
    while b"(qemu)" not in buf:
        buf += s.recv(65536)
    s.sendall(cmd.encode() + b"\n")
    buf = b""
    t0 = time.time()
    while time.time() - t0 < 5:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            break
        if not chunk:
            break
        buf += chunk
        if buf.rstrip().endswith(b"(qemu)"):
            break
    s.close()
    return buf.decode(errors="replace")


def cpus(text):
    out = []
    for m in re.finditer(r"CPU#(\d+)(.*?)(?=CPU#\d+|\Z)", text, re.S):
        pc = re.search(r"PC=([0-9a-f]+)", m.group(2))
        el = re.search(r"\b(EL\d[th])\b", m.group(2))
        out.append((int(m.group(1)), pc.group(1) if pc else "?", el.group(1) if el else "?"))
    return out


def main():
    repo, ksrc, image, ko, out = (os.path.abspath(x) for x in sys.argv[1:6])
    cpu, runs = sys.argv[6], int(sys.argv[7])
    run_n.build = pm.build
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="max2-")
    cpio = run_n.initramfs(ksrc, ko, work)
    d = os.path.join(out, "N2")
    os.makedirs(d, exist_ok=True)
    b, dtb = run_n.prepare(repo, cpio, 2, d, work)
    for i in range(runs):
        uart = os.path.join(d, f"uart{i:02d}.log")
        sock = os.path.join(work, f"mon{i}.sock")
        cmd = run_n.smp1.free_boot_cmd(b, image, dtb, cpio, run_n.IPA + run_n.rc.PA_OFFSET, uart)
        cmd = [cpu if x == "cortex-a72" else x for x in cmd]
        k = cmd.index("-monitor")
        cmd[k + 1] = f"unix:{sock},server,nowait"
        q = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        dumps = []
        for pause in (30, 2):
            time.sleep(pause)
            try:
                dumps.append(cpus(hmp(sock, "info registers -a")))
            except OSError as e:
                dumps.append([("monitor", str(e), "")])
        q.kill()
        q.wait()
        t = open(uart, errors="replace").read() if os.path.exists(uart) else ""
        print(f"cpu {cpu} {i:02d} demand={'KDAL-DEMAND-END' in t} probes={re.findall(r'PROBE-UNHANDLED[^\\n]*', t)[:3]}",
              flush=True)
        for n, dump in enumerate(dumps):
            print(f"    dump {n}: " + "; ".join(f"CPU{c} {el} PC={pc}" for c, pc, el in dump), flush=True)
        for x in [x for x in t.splitlines() if x.strip()][-12:]:
            print(f"    | {x[:200]}", flush=True)


if __name__ == "__main__":
    main()
