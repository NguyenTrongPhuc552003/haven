# Review R2's build, board-kit and CI findings (design and expectations)

Findings R2-H3, R2-H4, R2-X1 and R2-X2 of the independent review of
2026-12-20. **[F]** observed, **[S]** source, **[I]** inference, **[P]**
prediction.

## The problems

- **R2-H4, build identity.** `CMakeLists.txt` reads `VERSION` with
  `file(STRINGS)`, which adds no configure dependency, and the banner's
  commit has no mark for a modified tree. Observed in a clone of `main`
  (`68c7a42`), `arm64-qemu` build: after `VERSION` changed to 0.6.9,
  `cmake --build` did not configure again and the image still said
  `Version: 0.6.2`; after a tracked file was changed, the image still said
  `Commit:  68c7a42cf0be` with no mark [F]. `check_serial_sha.py`'s commit
  pattern also would not match a marked commit and would report "no Commit
  line" (row unknown, not a mismatch) [F, read].
- **R2-H3, MTE at first light.** HAVEN sets HCR_EL2.ATA when the CPU
  reports FEAT_MTE2 (record `20261219-mte-row`). Whether the CIX P1's
  memory system has tag storage is not in the sources, and CIX's own
  kernels turn MTE off [S, that record]. With ATA = 1 Linux stores real
  tags at boot; on a system without tag storage the outcome is not known
  [I].
- **R2-X1, runner retry.** `.github/workflows/runner-retry.yml` reruns a
  failed `macos` run whenever its `head_branch` is `main`, which a pull
  request from a fork's `main` also has [F, read].
- **R2-X2, privacy probes.** `board-kit.yml` and `r1-demo.yml` take 401,
  403, 404, "unauthorized", "denied" or "not found" from an anonymous
  fetch as privacy, and do not print which [F, read]. The review argued
  only 401/403 show privacy. Each probe fetches the same tag with
  credentials just before, so a 404 without them cannot mean the tag is
  absent [F, read]; the gap is only that the answer is not recorded.

## The changes [P]

- **R2-H4:** `VERSION` and the git ref log (`.git/logs/HEAD`) become
  configure dependencies whenever the commit comes from git; the commit
  gets `-dirty` when `git diff --quiet HEAD` reports tracked changes at
  configure time; `check_serial_sha.py` reads a `-dirty` commit and
  reports it as a mismatch.
- **R2-H3:** partition A's `bootargs` in the board tree get `arm64.nomte`
  until gate G3 shows the CIX P1's ID_AA64PFR1_EL1.MTE and its tag
  storage; HAVEN's ATA row stays (a Linux told `arm64.nomte` does not use
  tags whatever ATA is).
- **R2-X1:** the rerun also needs `workflow_run.event == 'push'` and the
  run's repository to be this one.
- **R2-X2:** kept, with the anonymous fetch's answer printed, so the
  evidence says which refusal it was.

## Expectations

| Row | Check | Expected |
| - | - | - |
| B1 | the clone test above with the change | after `VERSION` changes, the build configures again and the image says `Version: 0.6.9`; after a tracked file changes and the build configures, `Commit:  <12 hex>-dirty`; a clean tree, no mark |
| B2 | `tools/board/test_board_kit.py` with a new case | a `-dirty` banner commit is a MISMATCH; a clean one still matches |
| B3 | `gen_partition_a.py`'s tree | `bootargs = "earlycon panic=-1 arm64.nomte"`; the board kit job passes |
| B4 | CI (try bundle test, board kit, Linux jobs, gate) | pass; no banner in CI says `-dirty` |

## Results (pull request #315)

| Row | Result |
| - | - |
| B1 | holds: in a clone of this branch, a `VERSION` change made `cmake --build` configure again and the image said `Version: 0.6.9`, `Commit:  6989d44604f4-dirty` (the change itself is a tracked change); a commit then configured again and the image said `Commit:  7dfaa0a36fde` with no mark. The mark is taken at configure time: an edit with no reconfigure keeps the earlier answer [F] |
| B2 | holds: `test_board_kit.py` passes with the new case (a `-dirty` commit is a MISMATCH) [F] |
| B3 | holds: `gen_partition_a.py` on the fetched v7.3 tree and `configs/cix-p1/grant-cixp1-v2.json` gives `bootargs = "earlycon panic=-1 arm64.nomte"`; the board kit job passes (run 50651508471) [F] |
| B4 | holds: CI 50651508306 passes; every banner and configure line says commit `cf72a32fe8c8` with no mark [F] |
