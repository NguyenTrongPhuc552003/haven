#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rows W1 to W3 of README.md: do the boot protocol's bits for Pointer
Authentication and FEAT_MOPS let Linux boot on `-cpu max`?

Usage: probe_max3.py HAVEN_REPO KDAL_SRC IMAGE KDAL_KO OUT CPU FIX RUNS
As probe_max.py, with one scratch change on top (never merged):
  pac   HCR_EL2 also sets API and APK (Linux's booting.rst for Pointer
        Authentication when entered at EL1)
  mops  every CPU writes HCRX_EL2.MSCEn and MCE2 if ID_AA64MMFR1_EL1.HCX
        says HCRX_EL2 exists (booting.rst for FEAT_MOPS)
  both  pac and mops
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("probe_max", os.path.join(HERE, "probe_max.py"))
pm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pm)
run_n = pm.run_n

HCR = "\t(HCR_VM | HCR_RW | HCR_IMO | HCR_FMO | HCR_AMO | HCR_TSC)\n"
HCR_PAC = "\t(HCR_VM | HCR_RW | HCR_IMO | HCR_FMO | HCR_AMO | HCR_TSC | HCR_API | HCR_APK)\n"
CPTR = "\twrite_sysreg(CPTR_EL2_RES1, cptr_el2);\n"
MOPS = CPTR + """	{ /* probe (20261212-cpu-max): HCRX_EL2.MSCEn | MCE2 if HCRX_EL2 exists */
		uint64_t mmfr1;

		__asm__ volatile("mrs %0, id_aa64mmfr1_el1" : "=r"(mmfr1));
		if (((mmfr1 >> 40) & 0xfU) != 0U)
			__asm__ volatile("msr s3_4_c1_c2_2, %0\\n\\tisb"
					 : : "r"((uint64_t)((1U << 11) | (1U << 10))));
	}
"""


def make_build(fix):
    def build(repo, out, log, n):
        src = tempfile.mkdtemp(prefix="max3-src-")
        subprocess.run(f"git -C {repo} archive HEAD | tar -x -C {src}", shell=True, check=True)
        e = os.path.join(src, pm.E)
        s = open(e).read()
        assert s.count(pm.AT) == 1
        open(e, "w").write(s.replace(pm.AT, pm.PROBE + pm.AT))
        if fix in ("pac", "both"):
            p = os.path.join(src, "arch/arm64/include/asm/sysregs.h")
            s = open(p).read()
            assert s.count(HCR) == 1
            open(p, "w").write(s.replace(HCR, HCR_PAC))
        if fix in ("mops", "both"):
            p = os.path.join(src, "arch/arm64/cpu.c")
            s = open(p).read()
            assert s.count(CPTR) == 1
            open(p, "w").write(s.replace(CPTR, MOPS))
        with open(log, "w") as fh:
            subprocess.run(f"cmake --preset arm64-qemu -B {out} -DHAVEN_BOOT_PROFILE=qemu-psci "
                           f"-DHAVEN_PART_A_DTB_IPA=0x50000000 -DHAVEN_PART_A_VCPUS={n} && cmake --build {out}",
                           shell=True, cwd=src, stdout=fh, stderr=fh, check=True)
        shutil.rmtree(src)
        return out
    return build


if __name__ == "__main__":
    fix = sys.argv[7]
    pm.build = make_build(fix)
    sys.argv = sys.argv[:7] + sys.argv[8:]
    pm.main()
