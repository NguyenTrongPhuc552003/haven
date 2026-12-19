# The board kit: one download for the first board session (design and expectations)

Owner on 2026-12-13: "simply package and download the programs, SDKs,
executable files, libraries ... into a suitable final format onto the
board"; on 2026-12-17: "Totally approve", including decisions O1 to O5 of
the stabilization register (owner's records, `STABILIZATION.md`) and the
board kit. The kit's shape comes from the cross-repository review of
2026-12-13 (its B2 and B3), checked here against the loader
(`boot/efi/boot.c`, `layout.h`). **[F]** observed, **[I]** inference,
**[S]** from a source, **[P]** proposal or prediction.

Nothing here flashes the board. The owner copies the kit to a FAT32 USB
stick; removing the stick undoes everything.

## Design [P]

**K1. KDAL pin.** `ecosystem.lock.json` moves KDAL from 8596442 to the
merge of kdal #66 (`kdal.ko` builds on Linux before 6.13, dt-gen overlays
carry `"kdal,device"`, disabled nodes skipped, only GIC interrupts
counted). On purpose: the kit builds `kdal.ko` from the pinned commit.

**K2. First-light build (decision O2).** HAVEN's console on cix-p1 is
UART3, which is not on the J135 debug header; its 40-pin routing may need
another firmware, that is, a flash. CMake option `HAVEN_CIX_FIRST_LIGHT`
(cix-p1 only): HAVEN's console on UART2 (the firmware's console, on J135),
and partition A gets no UART (no stage-2 mapping, no SPI 330), so only
HAVEN writes UART2. The loader gets the same option (`FIRST_LIGHT=yes
boot/efi/build.sh`, output `haven-boot-first-light.efi`). Linux then runs
without a console; HAVEN's own lines (PSCI CPU_ON per secondary, the
partition stop line) show how far it got.

**K3. Partition A's board device tree in CI.** `gen_partition_a.py` moves
to `tools/board/` (the record keeps its copy as evidence); its Linux v7.3
inputs are fetched by `tools/board/fetch-dts.sh` from GitHub at commit
c03c1a14507dfaf8b856c2608f9ac216021fc222 and checked against the SHA-256
list the owner's `data/common/linux-dts-cix/v7.3/README.md` records. One
grant per variant, derived from `configs/cix-p1/grant-cixp1-v2.json`
(`tools/board/variant_grant.py`): N = 2, 3 or 8 vCPUs for A; B2 (B on CPUs
8 and 9); first light (A without UART2).

**K4. `board-kit.yml`.** One workflow builds every piece from one commit
and its lock: the cix-p1 loader and probe (no seed loaders), HAVEN for each
variant (`arm64-cix-p1-linux` preset plus N, B2 or first light),
`guest_b.bin`, the SDK kernel `Image` (gunzipped, from the pinned private
SDK), `initramfs.cpio` (KDAL's init and `kdal.ko`), each variant's
`partition-a.dtb` with `linux,initrd-start/-end` for that cpio, checked
with `dt_check.py` against its grant. It lays them out as the stick,
writes `KIT.json` (schema `haven-board-kit/1`) and `SHA256SUMS`, and
checks the layout. On a pull request it stops there (the kit holds the
private SDK kernel, so nothing is uploaded from a public repository's
pull request). On request from `main` it pushes the kit as a private GHCR
package `haven-board-kit:board-YYYYMMDD.N`, after the same visibility
probe as r1-demo (an access error required, with a positive control).

**K5. On the stick.** The loader opens fixed names at the volume root,
so one variant is active at a time:

```
HAVENKIT.TXT KIT.json SHA256SUMS README.txt startup.nsh probe.nsh
boot-first-light.nsh boot-n2.nsh boot-n3.nsh boot-n8.nsh boot-b2.nsh
haven-probe.efi haven-boot.efi haven-boot-first-light.efi
Image initramfs.cpio guest_b.bin            (shared by every variant)
haven.bin partition-a.dtb                   (the active variant, n2 at first)
variants/<v>/haven.bin partition-a.dtb grant.json
linux/capture.sh                            (stock vendor Linux, read-only)
host/verify-kit.py check-serial-sha.py      (on the Mac)
logs/
```

`startup.nsh` only prints the steps; it never boots HAVEN. `probe.nsh`
finds the stick by `HAVENKIT.TXT`, runs `haven-probe.efi` and the shell's
`memmap`, writing to `logs\`. `boot-<v>.nsh` copies that variant's files
to the root and starts the loader for it. `verify-kit.py` reads the probe
log and says whether CurrentEL is 2, E2H is 0, the boot CPU is MPIDR
0x400 and HAVEN's three ranges are free. `check-serial-sha.py` compares
the loader's printed SHA-256 lines with `KIT.json`.

## Expectations

| Row | Check | Expected |
| - | - | - |
| K1 | CI's Linux job and the campaign's `linux2` and `linux3` after the pin move | all markers; 0 verdict changes, 0 disagreements against the baselines; demand still MMIO 0x9030000 and INTID 39 |
| K2 | cix-p1 build with `HAVEN_CIX_FIRST_LIGHT=ON`; loader with `FIRST_LIGHT=yes` | both build; the image's console base is UART2 (0x040D0000) and partition A has no UART region (read from the map file or the ELF); every other build unchanged |
| K3a | `fetch-dts.sh` | 13 files, every SHA-256 as recorded; a changed byte fails |
| K3b | `tools/board/gen_partition_a.py` with the v2 grant, N = 8, no initrd | the same DTB bytes as the record's `partition-a.dtb` (A's part of the v0 and v2 grants is the same) |
| K3c | each variant's DTB | `dt_check.py` against its grant: no finding; first light: no UART node |
| K4 | `board-kit.yml` on the pull request | builds every piece, `SHA256SUMS` verifies, `KIT.json` lists every file with its size and SHA-256, layout check passes; no upload |
| K5 | `verify-kit.py` on the probe log of CI's UEFI probe run (QEMU) and on a hand-made log | QEMU: CurrentEL 2 and E2H 0 found, the cix-p1 ranges reported as not checkable (QEMU's memory map differs); hand-made board log: each of the four answers as written |
| K6 | after merge, `board-kit.yml` on request from `main` | a private package `board-YYYYMMDD.1`; the anonymous fetch refused with an access error |

## Results (pull request #289)

| Row | Result |
| - | - |
| K1 | holds: CI's Linux job passed; `linux2` 3 of 3 cases and `linux3` 6 of 6 against the baselines: 0 verdict changes, 0 finding-line changes, 0 disagreements (runs 50081522812, 50081527196); M5 unchanged, so the demand is still MMIO 0x9030000 and INTID 39 [F] |
| K2 | holds: both build (local and CI); the first-light image has no UART2 region in partition A's map (0 entries against 2 in the normal build) and its console references 0x040D0000; the other cix-p1 builds are unchanged [F] |
| K3a | holds: 13 files, every SHA-256 as recorded (local and CI); one changed byte fails the fetch [F] |
| K3b | holds: the same bytes as the record's `partition-a.dtb` [F] |
| K3c | holds: `dt_check.py` reports no finding for n2, n3, n8, b2 and first light; the first-light DTB has no UART node (`test_first_light_has_no_uart`) [F] |
| K4 | holds: the job builds the five variants (52944 to 53328 bytes), lays out 37 files, `SHA256SUMS` verifies 37 files, the layout and size checks pass; nothing is uploaded on a pull request [F] |
| K5 | holds in part. QEMU (the job's smoke run, 6 GiB): CurrentEL 2 and E2H 0 PASS; boot CPU FAIL (MPIDR 0x80000000, QEMU's, as expected); the three cix-p1 ranges were reported free (PASS), not "not checkable" as written: with 6 GiB QEMU's RAM covers them, so the probe could check them, and the answer is right for that memory map. The expectation was wrong, not the tool. Hand-made logs: the six `verify_kit` cases pass (all pass, E2H set, EL1, another boot CPU, HAVEN range taken, missing lines unknown) [F] |
| K6 | holds on the second try (2026-12-19, run 50460004272, from `main` 3c80bc1). The first try (2026-12-17, run 50083890313) stopped on the privacy guard: GHCR created the new package public, following the public repository, and only the visibility probe tag (no kit content) was pushed. The owner set the package private; on the second try the anonymous probe fetch was refused, the kit was pushed as `haven-board-kit:board-20261219.4` (digest `sha256:953429b2...4606`), and the anonymous fetch of that tag was refused too. The job's own checks passed first: 37 files, `SHA256SUMS` OK, smoke PASS [F] |
