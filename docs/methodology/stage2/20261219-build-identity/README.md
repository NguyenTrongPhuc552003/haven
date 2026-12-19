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

## Results (pull request #297)

| Row | Result |
| - | - |
| B1 | holds: QEMU (`qemu-direct-check.sh`, cortex-a72): `Version: 0.6.2`, `Commit:  52bc20c1d578` (HEAD of that checkout), `Options: platform qemu-virt, profile qemu-direct, partition A vCPUs 1, partition B vCPUs 1, first light off`; the date line unchanged. In CI the commit is the pull request's merge commit (`83a86ecff045`, parents `52bc20c` and `19c5c98`), the commit CI builds [F] |
| B2 | holds: two builds in two directories, `haven.bin` byte-identical (`cmp`) [F] |
| B3 | holds: `test_banner_commit` (equal, different, absent, `unknown`) passes with the other 11 board-kit tests [F] |
| B4 | holds: every CI boot passes; controls 6 of 6 against the baseline, 0 verdict changes (run 50464940128) [F] |

On the board, `check-serial-sha.py` now reports the banner's commit
against `KIT.json`; a kit built by `board-kit.yml` from `main` records the
same commit it builds (`make_kit.py` reads HEAD in that checkout) [I, to be
seen on the first board log].

## After merge: the try bundle (B5)

**[F]** The first try-release run after the merge (2026-12-19, run
50466997893, tag `try-20261219.1`) stopped at its own check T2: the
bundle's `haven.bin` differed from a checkout build's at byte 32574.
`make-try-bundle.sh` builds from `git archive HEAD`, which has no `.git`,
so its banner said `Commit: unknown` while the checkout's named the
commit. B2 compared two checkout builds and did not cover a build from an
exported tree: the expectation was too narrow, and the change broke T2.

**Fix [P].** CMake takes the commit from the environment
(`HAVEN_BUILD_COMMIT`, hexadecimal, at least 7 digits, cut to 12) when it
is set, as `SOURCE_DATE_EPOCH` already is; `make-try-bundle.sh` exports
it. The campaign's builds from an exported (and mutated) tree keep
`unknown`: that tree is no commit.

| Row | Check | Expected |
| - | - | - |
| B5 | `make-try-bundle.sh`, then a checkout build of the same commit | `haven.bin` byte-identical; the bundle's banner names the commit |
| B6 | try-release from `main` after the fix | T2 passes; the draft is made |

B5 was run locally before the commit: identical, `Commit:` the commit's
12 digits [F].
