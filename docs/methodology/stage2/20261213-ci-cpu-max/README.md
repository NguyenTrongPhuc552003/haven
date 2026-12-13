# Linux on `-cpu max` in every pull request's CI (design and expectations)

Owner on 2026-12-13: "Approve" (next action 2 after
`../20261212-el1-boot-protocol/`).

## Problem

HAVEN's EL1 boot protocol (#282) made Linux boot on CPU models with
Pointer Authentication, MOPS, SVE and SME. CI boots Linux only on
`cortex-a72`, which has none of them [F], so a change that breaks one of
those rows would pass every check, and Linux would again stop on the
board's Armv9 cores.

## Design [P]

- `run_n.py` (`../20261112-multi-vcpu-n/`) takes an optional sixth
  argument, the QEMU CPU model (default `cortex-a72`, so every existing
  caller is unchanged).
- The `linux-partition` job boots Linux in partition A on `-cpu max` with
  2 and 3 vCPUs, after the `cortex-a72` boots, into `build/linux-max`, and
  checks the logs with `scripts/qemu/linux-partition-check.py`.
- `linux-partition-check.py` also fails on HAVEN's "unhandled exception"
  line, for every CPU model.

`max` is QEMU's model with every feature QEMU implements; it is not a real
core, but it is the widest coverage QEMU offers of the rows in
`booting.rst` [S, QEMU documentation].

## Expectations

| Row | Check | Expected |
| - | - | - |
| C1 | the `linux-partition` job on this pull request | passes: on `max`, both runs carry every marker and none of the forbidden lines; the `cortex-a72` runs as before |
| C2 | negative control: a probe branch with the Pointer Authentication row removed from `src/core/boot_protocol.c` | the job fails at the `max` check with "found: HAVEN: unhandled exception" for N = 2; the `cortex-a72` steps still pass (no Pointer Authentication there) |
| C3 | the job's time | grows by less than 2 minutes (a `max` boot took 5 to 6 s in `20261212-el1-boot-protocol`, plus two HAVEN builds) |
| C4 | trusted code | unchanged: only CI, a record script and a check script change |
