#!/usr/bin/env python3
"""Rows M8 and M9 of README.md: Linux in partition A with N = 2 and N = 3
vCPUs on qemu-virt (qemu-psci, -smp 4), the free boot of SMP1's F1.
Usage: run_n.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT [CPU]
CPU: QEMU CPU model, default cortex-a72 (../20261213-ci-cpu-max).
Reuses ../20261108-multi-vcpu/run_smp1.py (its case set's tree, initramfs,
QEMU command and stop condition); the tree gets N cpu nodes and N
redistributor frames, HAVEN is built from the repository's HEAD with
-DHAVEN_PART_A_VCPUS=N. Writes OUT/N<n>/uart.log and OUT/results.md.
initramfs(), prepare() and boot() are also used by
../20261114-console-drain/stress.py.
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "smp1", os.path.join(HERE, "..", "20261108-multi-vcpu", "run_smp1.py"))
smp1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smp1)
rc = smp1.rc
IPA = 0x48000000  # partition A's initramfs (IPA)


def tree(s, n):
    """SMP1's base tree with n cpu nodes (reg 0 to n-1) and n frames."""
    assert s.count(smp1.CPU0) == 1 and s.count(smp1.GICR1) == 1
    cpus = smp1.CPU0 + "".join(
        f'\t\tcpu@{i} {{\n\t\t\tdevice_type = "cpu";\n\t\t\tcompatible = "arm,cortex-a72";\n'
        f'\t\t\treg = <0x{i}>;\n\t\t\tenable-method = "psci";\n\t\t}};\n' for i in range(1, n))
    gicr = f"<0x0 0x080a0000 0x0 {n * 0x20000:#x}>;\t/* GICR, {n} CPUs */"
    return s.replace(smp1.CPU0, cpus, 1).replace(smp1.GICR1, gicr, 1)


def build(repo, out, log, n):
    src = tempfile.mkdtemp(prefix="smpn-src-")
    subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
    with open(log, "w") as fh:
        subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                       f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} && cmake --build {out}",
                       shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
    shutil.rmtree(src)
    return out


def initramfs(ksrc, ko, work):
    """WORK/initramfs.cpio: KDAL's kunit-init.c as /init, and kdal.ko."""
    init, cpio = os.path.join(work, "init"), os.path.join(work, "initramfs.cpio")
    subprocess.run(["clang", "--target=aarch64-linux-gnu", "-ffreestanding", "-nostdlib", "-static", "-O2",
                    "-fno-stack-protector", "-fuse-ld=lld", "-Wl,-e,_start", "-o", init,
                    os.path.join(ksrc, "scripts/ci/kunit-init.c")], check=True)
    subprocess.run([sys.executable, os.path.join(ksrc, "scripts/ci/mkcpio.py"), cpio, init, ko], check=True)
    return cpio


def prepare(repo, cpio, n, d, work):
    """Partition A's tree for n vCPUs (D/partition-a.dts) and HAVEN built for
    n (log in D/build.log); returns (build directory, DTB path)."""
    dts = os.path.join(d, "partition-a.dts")
    with open(dts, "w") as fh:
        fh.write(tree(rc.dts(rc.CASES["B0"][2], IPA, IPA + os.path.getsize(cpio)), n))
    dtb = os.path.join(work, f"n{n}.dtb")
    subprocess.run(["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb, dts], check=True)
    return build(repo, os.path.join(work, f"build{n}"), os.path.join(d, "build.log"), n), dtb


def boot(b, image, dtb, cpio, uart):
    """One free boot (UART written fresh); returns the seconds it took."""
    return smp1.free_boot(b, image, dtb, cpio, IPA + rc.PA_OFFSET, uart)


def main():
    repo, ksrc, image, ko, out = (os.path.abspath(x) for x in sys.argv[1:6])
    if len(sys.argv) > 6 and sys.argv[6] != "cortex-a72":
        cpu, orig = sys.argv[6], smp1.free_boot_cmd
        smp1.free_boot_cmd = lambda *a: [cpu if x == "cortex-a72" else x for x in orig(*a)]
    os.makedirs(out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="smpn-")
    cpio = initramfs(ksrc, ko, work)
    lines = []
    for n in (2, 3):
        d = os.path.join(out, f"N{n}")
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        b, dtb = prepare(repo, cpio, n, d, work)
        uart = os.path.join(d, "uart.log")
        secs = boot(b, image, dtb, cpio, uart)
        t = open(uart, errors="replace").read()
        lines += [f"## N = {n} free boot ({secs} s)", ""]
        for label, pat in [("Linux CPUs", r"smp: Brought up|CPU[0-9]: Booted|failed to come online"),
                           ("KDAL", r"KDAL-DEMAND-END"),
                           ("HAVEN vCPU start", r"partition A has|partition A vCPU|CPU [0-9] ready"),
                           ("Delivered", r"virtual interrupts delivered"),
                           ("Stops", r"partition stopped|parked|did not stop|EL2 FATAL"),
                           ("Partition B", r"partition B started|not started"),
                           ("Not delivered", r"not delivered")]:
            lines.append(f"- {label}: " + (" / ".join(f"`{x}`" for x in smp1.pick(t, pat, 8)) or "none"))
        lines.append("")
    with open(os.path.join(out, "results.md"), "w") as fh:
        fh.write("# N-vCPU runs (generated by run_n.py)\n\n" + "\n".join(lines))
    print("\n".join(lines))
    shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
