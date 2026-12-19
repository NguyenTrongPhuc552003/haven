# One cross-compiler choice for the script and CMake (design and expectations)

Finding HT-12 of the independent review of 2026-12-13 (owner's records,
`STABILIZATION.md`), its first half. **[F]** observed, **[P]** proposal.

## The problem [F]

`scripts/compile/build-arm64.sh` looks for `aarch64-unknown-linux-gnu-`,
then `aarch64-linux-gnu-`, then `aarch64-none-elf-`, prints the one it
found and passes it as `CROSS_COMPILE`. `cmake/arm64.cmake` ignores
`CROSS_COMPILE` and looks for `aarch64-linux-gnu-`, then
`aarch64-unknown-linux-gnu-`, then `aarch64-elf-`. With two toolchains
installed the script names one compiler while CMake builds with the other
(and `size` runs from the first); with only `aarch64-none-elf-` the script
goes ahead and CMake stops.

## The change [P]

`cmake/arm64.cmake` uses `CROSS_COMPILE` from the environment when it is
set (and stops if `${CROSS_COMPILE}gcc` is not found); otherwise both look
in one order: `aarch64-linux-gnu-` (CI's), `aarch64-unknown-linux-gnu-`,
`aarch64-elf-` (Homebrew), `aarch64-none-elf-` (Arm's GNU toolchain).
CI has only `aarch64-linux-gnu-`, so its images do not change.

The second half of HT-12 (GNU-only tools in scripts meant for the Mac)
names no script; it stays open until one is found failing.

## Expectations

| Row | Check | Expected |
| - | - | - |
| T1 | configure with `CROSS_COMPILE=aarch64-linux-gnu-` | that prefix |
| T2 | configure with `CROSS_COMPILE=nonexistent-` | stops, naming `nonexistent-gcc` |
| T3 | configure without `CROSS_COMPILE` | `aarch64-linux-gnu-`, as before; `haven.bin` byte-identical to `main`'s |
| T4 | `build-arm64.sh` | names the prefix CMake uses |
| T5 | CI | passes |

## Results

| Row | Result |
| - | - |
| T1 | holds: `CMakeCCompiler.cmake` names `/usr/bin/aarch64-linux-gnu-gcc` [F] |
| T2 | holds: "CROSS_COMPILE=nonexistent-: nonexistent-gcc not found", exit 1 [F] |
| T3 | holds: `aarch64-linux-gnu-gcc`; `haven.bin` byte-identical to `main`'s (`cmp`) [F] |
| T4 | holds: the script says `aarch64-linux-gnu-gcc` and CMake built with it [F] |
| T5 | holds: CI on pull request #305 passed (every job), merged [F] |

Only one cross toolchain is installed where these ran, so the two-toolchain
case itself was not run; T1 shows that CMake now follows the script's
choice, which removes it [I].
