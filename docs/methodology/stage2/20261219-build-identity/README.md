# A board build that says what it is (design and expectations)

Finding HT-07 of the independent review of 2026-12-13 (owner's records,
`STABILIZATION.md`, work item 11). **[F]** observed, **[I]** inference,
**[P]** proposal or prediction.

## The problem [F]

The banner (`src/core/init.c`) prints "Version: 0.6.2", typed by hand, and
the build date. The version is also in `VERSION` and in `CMakeLists.txt`
(`project(haven VERSION 0.6.2)`): three copies, nothing checks that they
agree. Nothing on the UART says which commit was built or with which
options (platform, boot profile, partition A's vCPUs, first light). On the
board, a serial log therefore cannot be tied to a kit: `KIT.json` records
`haven_commit`, the banner does not. `v0.6.2` was never tagged (a release
is the owner's to publish, not this change's).

## The change [P]

- `CMakeLists.txt` reads the version from `VERSION` (one copy); the banner
  prints it from a compile definition.
- The banner prints `Commit:` (HEAD's 12-digit hash, taken when CMake
  configures; `cmake/reproducible.cmake` already configures again when
  HEAD moves, for `SOURCE_DATE_EPOCH`) and `Options:` (platform, boot
  profile, partition A's vCPUs, first light). No checkout: `unknown`.
- `tools/board/check_serial_sha.py` compares the banner's commit with
  `KIT.json`'s `haven_commit`: a different commit is a mismatch, a log
  without a banner says so and fails nothing.
- The date line stays: it comes from the commit's time
  (`SOURCE_DATE_EPOCH`), so two builds of one commit stay identical.

## Expectations

| Row | Check | Expected |
| - | - | - |
| B1 | the `arm64-qemu` build booted in QEMU (`qemu-direct-check.sh`, its UART log) | `Version: 0.6.2`, `Commit:` equal to `git rev-parse --short=12 HEAD`, `Options: platform qemu-virt, profile qemu-direct, partition A vCPUs 1, first light off` |
| B2 | two builds of one commit in two directories | `haven.bin` byte-identical |
| B3 | `test_board_kit.py`: banner commit equal to `KIT.json`, different, absent | ok; MISMATCH; "no banner" with no failure |
| B4 | CI boots and the campaign's controls against the baseline | pass; 0 verdict changes |

## Results

To be written after the runs.
