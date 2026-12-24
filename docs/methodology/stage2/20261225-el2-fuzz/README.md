# Fuzzing the EL2 code a partition reaches (2026-12-25)

**[F]** observed, **[S]** source, **[I]** inference, **[P]** proposal.

**Why.** Every host test of the EL2 code checks inputs someone thought of.
A partition controls more than that: the syndrome of each trapped access
(through the instruction it runs), the address, every register value,
each PSCI argument. The thesis claims a partition cannot break isolation
through these interfaces; a fuzzer tries inputs nobody wrote down, and the
checks below say what "break" means. HAVEN had no fuzzing (KDAL fuzzes its
compiler, ELMOS its archive and sums parsers).

**What [P].** `tests/fuzz/fuzz_el2.c`, one target over four surfaces (the
first input byte picks one):

1. a trapped load or store: `hv_mmio_decode`, then `hv_mmio_emulate` into
   the vGIC distributor and two redistributor frames registered as HAVEN
   registers them, at addresses below, inside, across and above them;
2. the vGIC registers directly (`hv_vgic_gicd_access`,
   `hv_vgic_gicr_access`, `hv_vgic_sgi`), any offset, size and value;
3. PSCI calls of a partition of 1 to `HV_PSCI_MAX_VCPUS` vCPUs
   (`hv_psci_call_vcpus`, `hv_partition_peers`, `hv_psci_name`);
4. trapped system register accesses (`hv_handle_sysreg_trap`, EC 0x18,
   ICC_SGI1R_EL1 included), with SGIs enabled or not, one vCPU or several.

The interrupts the partition owns, the saved register frame and the vCPU
states come from the input too. Checked on every call, beyond the
sanitizers: an interrupt is enabled in hardware only if the partition owns
it; nothing is written past the saved frame; a decoded access has size 1,
2, 4 or 8 and a register 0..31; PSCI starts only a listed vCPU that was off
and every vCPU state stays ON, OFF or ON_PENDING; an injected or posted
SGI has an INTID below 16 and a known CPU; a trapped system register
access steps over its instruction. A broken check aborts.

Two builds (`tests/CMakeLists.txt`): `fuzz_el2_replay` and
`fuzz_el2_replay_cix` (the cix-p1 widths: 352 interrupts, 8 vCPUs, 72
regions), host tests that run 20000 fixed-seed inputs (or the files named
on the command line) on every pull request and under ASan/UBSan in the
deep tier; and `fuzz_el2` with libFuzzer under `-DHAVEN_FUZZ=ON` (clang),
which the deep tier (weekly CI) runs for 300 s.

| Row | Check | Expected | Result |
|---|---|---|---|
| F1 | the replay tests in the host test suite, both widths | pass | holds: 2 of 2 [F, local, gcc 13] |
| F2 | a mutant: `vgic.c` without the `owned()` check before `hw_enable` | the replay aborts with the ownership message | holds: "hw_enable of an interrupt the partition does not own" on the first inputs [F, local; the mutant is not committed] |
| F3 | line coverage of the four sources after 200000 replay inputs (gcov) | most lines reached | mmio.c 93.4 %, vgic.c 94.4 %, psci.c 96.2 %, sysreg_trap.c 83.3 % [F, local] |
| F4 | 2000000 replay inputs per width under ASan and UBSan, three seeds at 64 interrupts | no report, no property broken | holds [F, local]: nothing found, which says the surfaces hold for random inputs, not that they are proven |
| F5 | the deep tier with libFuzzer, dispatched on the branch (weekly deep checks) | builds, runs 300 s, no crash | holds: "fuzz_el2: 5965083 runs in 301 s, nothing found"; gate deep PASS (run 51640390395) [F] |
| F6 | the pull request's CI (host tests on Linux) | passes | holds: host unit tests on Ubuntu and on Windows pass with the two replay tests [F] |

Not covered: the stage-2 fault path that is not MMIO, the SMMU command
queue, timers and the exception entry in assembly (they need the hardware
model or the image; the campaigns cover them).
