#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows X1 to X3 of README.md: why Linux in partition A does not boot
under HAVEN with QEMU's `-cpu max`.

Usage: probe_max.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT CPU RUNS
Builds a scratch copy of HEAD (Linux on 2 vCPUs, run_n.py's free boot)
with one probe: the first three synchronous exceptions per CPU that
HAVEN's EL2 handler does not handle are printed with their EC, ESR and
ELR. Boots RUNS times with `-cpu CPU` (a model, or `max` with options such
as `max,pauth=off`) and prints, per boot, whether KDAL's demand came, the
probe lines and the last lines of the UART.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "run_n", os.path.join(HERE, "..", "20261112-multi-vcpu-n", "run_n.py"))
run_n = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_n)

E = "src/core/exc/el2_exceptions.c"
AT = """	if (global_handlers[HV_EXC_SYNC])
		global_handlers[HV_EXC_SYNC](&current_exc_context);
}

void hv_handle_irq("""
PROBE = """#ifdef HAVEN_ARCH_ARM64
	{ /* probe (20261212-cpu-max): an exception nothing handles */
		static volatile hv_u32 probe_seen[16];
		extern uint32_t hv_arch_cpu_id(void);
		uint32_t c = hv_arch_cpu_id() & 15U;
		hv_u64 elr;

		__asm__ volatile("mrs %0, elr_el2" : "=r"(elr));
		if (global_handlers[HV_EXC_SYNC] == NULL && probe_seen[c] < 3U) {
			probe_seen[c]++;
			if (hv_printk)
				hv_printk("PROBE-UNHANDLED CPU %u EC 0x%x ESR 0x%lx ELR 0x%lx\\n",
					  (unsigned)c, (unsigned)((esr >> 26) & 0x3fU),
					  (unsigned long)esr, (unsigned long)elr);
		}
	}
#endif
"""


def build(repo, out, log, n):
    src = tempfile.mkdtemp(prefix="max-src-")
    subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
    p = os.path.join(src, E)
    s = open(p).read()
    assert s.count(AT) == 1, "hv_handle_sync's end not found once"
    open(p, "w").write(s.replace(AT, PROBE + AT))
    with open(log, "w") as fh:
        subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                       f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} && cmake --build {out}",
                       shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
    shutil.rmtree(src)
    return out


def main():
    repo, ksrc, image, ko, out = (os.path.abspath(x) for x in sys.argv[1:6])
    cpu, runs = sys.argv[6], int(sys.argv[7])
    run_n.build = build
    smp1 = run_n.smp1
    orig = smp1.free_boot_cmd
    smp1.free_boot_cmd = lambda *a: [cpu if x == "cortex-a72" else x for x in orig(*a)]
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="max-")
    cpio = run_n.initramfs(ksrc, ko, work)
    commit = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    print(f"cpu {cpu}: building {commit}", flush=True)
    d = os.path.join(out, "N2")
    os.makedirs(d, exist_ok=True)
    b, dtb = run_n.prepare(repo, cpio, 2, d, work)
    for i in range(runs):
        uart = os.path.join(d, f"uart{i:02d}.log")
        try:
            secs = run_n.boot(b, image, dtb, cpio, uart)
        except Exception as e:  # QEMU refusing the CPU options is a result too
            print(f"cpu {cpu} {i:02d} QEMU failed: {e}", flush=True)
            continue
        t = open(uart, errors="replace").read() if os.path.exists(uart) else ""
        probes = re.findall(r"PROBE-UNHANDLED[^\n]*", t)
        tail = [x for x in t.splitlines() if x.strip()][-8:]
        print(f"cpu {cpu} {i:02d} secs={secs} demand={'KDAL-DEMAND-END' in t} "
              f"linux={'Linux version' in t} probes={probes}", flush=True)
        for x in tail:
            print(f"    | {x[:200]}", flush=True)
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
