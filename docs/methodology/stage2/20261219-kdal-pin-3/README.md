# KDAL pin move 3: the root-only device node (design and expectations)

HAVEN's pin moves from KDAL `e090f67` to `430726e` (kdal #69, a CI retry
for macOS runner misses, and #70, KD-09: `/dev/kdal` is `0600` and only
KDAL's ioctl type reaches a driver). The board kit's initramfs is KDAL's
`scripts/ci/kunit-init.c` (`tools/board/make-initramfs.sh`), which since
#70 also mounts devtmpfs after the demand and prints the node's mode.
**[F]** observed, **[P]** prediction.

## Expectations

| Row | Check | Expected |
| - | - | - |
| K1 | CI's Linux job (2 and 3 vCPUs, `-cpu max`, beside B with 2 vCPUs) and its M5 step | pass; the same demand as `20261219-kdal-demand-v2` (5 regions, M5 pass) |
| K2 | the campaign's `linux2` (3 cases) and `linux3` (6 cases) against their baselines | 0 verdict changes, 0 disagreements |
| K3 | the board kit job on this pull request | passes; the kit's initramfs holds the new init |

## Results (pull request #298)

| Row | Result |
| - | - |
| K1 | holds: CI's Linux job passes; M5 pass on 2 and 3 vCPUs with the same baseline [F] |
| K2 | holds: `linux2` 3 of 3 and `linux3` 6 of 6, 0 verdict changes, 0 disagreements (runs 50465980611, 50465982793) [F] |
| K3 | holds: the board kit job ran on this pull request (its paths now include `ecosystem.lock.json`), KDAL checked out at `430726e`, initramfs 1359992 bytes, 37 files, `SHA256SUMS` OK, smoke PASS [F] |
