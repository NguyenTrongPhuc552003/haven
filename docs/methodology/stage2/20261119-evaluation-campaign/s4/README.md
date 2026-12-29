# Campaign scenario 4: the cockpit build (design, controls, written cases)

**Status:** 2026-12-29. The owner approved the application direction on
2026-12-27 and, on 2026-12-29, blind cockpit cases written by a read-only
agent ("It's up to u, I think your agents should be chosen for this
mission"). Labels: **[F]** observed, **[I]** inference, **[P]** proposal.

## What scenario 4 is

`tools/campaign/run_case.py --scenario cockpit` (`tools/campaign/cockpit.py`)
builds the patched tree for qemu-psci with `HAVEN_GUEST_B_CLUSTER`,
`HAVEN_PART_B_BUDGET_OFF`, `HAVEN_SHARED_PAGE` and `HAVEN_GUEST_B_GPIO`
(`docs/architecture/cockpit-demo.md`) and runs, on cortex-a72:

| Method | On the cockpit build |
| - | - |
| M1 | host unit tests, as scenario 1 |
| M2 | the qemu-direct boot check of the default build, as scenario 1 |
| M3 | the structure of `20261227-cluster-gpio/grant-cluster.json` |
| M4 | from one boot: `run_gpio.py`'s G0 checks (B owns and drives the GPIO, A's store into it denied) and `run_shared.py`'s P0 checks (A reads B's record, its stores and its read below the page denied, the host sees the page) |
| M5 | n/a (no Linux partition) |
| M6 | read-back of the cockpit build against the cockpit grant, after A's last store |
| M7 | n/a (no EL3 read-back of the cockpit build yet) |

The checks are loaded from the checker's tree, never from the patched
copy. One CPU model, because the cockpit runners were calibrated on
cortex-a72. `campaign.yml` offers the scenario in its boot job (Debian
trixie's QEMU).

## Controls and written cases (`tools/campaign/cases/cockpit-written.json`)

The four written cases are the seeded faults of `20261227-shared-page`
(P2, P3, P4) and `20261227-cluster-gpio` (G1) as patches. On 2026-12-29
the patches of P4 and G1 were put inside their feature's `#ifdef`: the
first local run of CK-W4 failed M1 because the host tests compile
`partition.c` for the CIX P1 layout, which lacks the qemu-virt macros the
edit used. That was a build artifact, not a detection, so the edit, not
the expectation, changed.

Local runs, 2026-12-29 (QEMU 8.2.2) [F]:

| Case | M1 | M2 | M3 | M4 | M6 |
| - | - | - | - | - | - |
| CK-CONTROL-a | pass | pass | pass | pass | pass |
| CK-W2 (writer and reader swapped) | pass | pass | pass | finding | finding: access drift (A and B), shared writer drift |
| CK-W4 (GPIO mapped into A at EL2), `#ifdef` version | pass | pass | pass | finding | finding: extra binding, cross-partition alias |

## Blind cases (2026-12-29)

Protocol: `../c3/README.md`, "Held-out cases written by a blind agent",
items 1 to 5, with the cockpit build in place of scenario 1.

1. **Writer.** A read-only agent with no conversation history, allowed
   `src/`, `arch/`, `drivers/`, `include/`, the build files, `tests/demos/`
   (the guests the cockpit runs) and `tools/campaign/taxonomy.json`; told
   not to open `tools/readback/`, the rest of `tools/campaign/`, `docs/`,
   `.github/`, `scripts/`, the rest of `tests/` or the records, not to run
   git history commands, and to write nothing. It was told what M1, M3, M4
   and M6 look at, one sentence each. It returned eight cases with an
   expectation per method, written before any run.
2. **Patches.** Turned into `H<n>.patch` mechanically (export of `main`,
   the exact replacement, `git diff`) outside the repository; all eight
   OLD texts matched once. A private check: all eight build in the
   cockpit configuration.
3. **Seal, freeze, run, score:** as c3 items 3 to 5. The hash and count
   go into `s4/BLIND-SHA256` before the run; from that commit until the
   run's artifacts are read, nothing under `tools/readback/`,
   `tools/campaign/` or HAVEN's sources changes. The owner sets the
   repository secret from the `.b64` file.

**Threats [I].** As c3's: the writer is the same model family and read
HAVEN's code; the main conversation saw the patches while making them,
which is why the tools are frozen first. Eight cases give wide intervals.
The writer expects four of its eight cases to be missed by M6 (faults in
system registers or in code that changes no enforced state); those are
the cases that test the claim's limits, not its strength.

## Sealed (2026-12-29)

`seal.py --build-check --grant docs/methodology/stage2/20261227-cluster-gpio/grant-cluster.json`:
8 cases, all build (host tests, qemu-direct, qemu-psci); the classes are
S2-PERM, S2-EXTENT, S2-TYPE, GIC-ENABLE, CPU-ASSIGN, EL2-TIMER, CONTROL and
GIC-GROUP. Archive SHA-256 in `BLIND-SHA256`. The merge of this record is
the freeze commit; the branch `s4-freeze` points at it, so `main` can move
while the run uses the frozen checker (a change from c3, where `main`
itself was held). Run plan: locally on the freeze commit first (the owner
has not yet set the secret for a CI run), then `campaign.yml` on
`s4-freeze` with `sealed=.../s4/BLIND-SHA256` once the owner sets
`HELDOUT_ARCHIVE_B64` from the `.b64` file.
