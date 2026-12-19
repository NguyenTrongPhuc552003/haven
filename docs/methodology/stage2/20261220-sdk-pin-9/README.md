# The SDK pin moves from linux-6.18-5 to linux-6.18-9 (expectations)

**[F]** observed, **[I]** inference, **[P]** prediction.

## Why

HAVEN pins ELMOS's SDK `linux-6.18-5` (ELMOS `8ae1437`, run 5). The
current one is `linux-6.18-9` (ELMOS `5fc614f`, run 9, digest
`sha256:484938e3...1512253`), the first built behind ELMOS's privacy
probe and with its config-fragment check (ELMOS EL-14 and `cf3da62`).
KDAL's CI pins the same SDK and moves with it.

## What differs, observed first [F]

A probe pulled both by digest (run 50514499941, branch
`probe-sdk-diff`, not merged):

- both: Linux release `6.18.0`, the same tarball SHA-256, "arm64
  defconfig + sdk/kernel.cfg";
- `config`: two lines, the runner's Rust toolchain version
  (`CONFIG_RUSTC_VERSION` 109901 to 110001, `CONFIG_RUSTC_LLVM_VERSION`
  230101 to 230105);
- `Image.gz` 14750294 to 14750321 bytes, the uncompressed Images differ
  [I, the build is not bit-reproducible across runner images; not
  investigated];
- `rootfs.ext4.gz` 5065501 to 5083098 bytes (alpine:3 pulled again) [I].

## Expectations

| Row | Check | Expected |
| - | - | - |
| P1 | the pin check (`ecosystem.py check-sdk`) in CI's Linux jobs | "SDK built from ELMOS 5fc614f, run 9"; `linux-6.18-9` resolves to the pinned digest |
| P2 | CI: every Linux boot, KDAL's demand, the try bundle test | pass, as at `main` |
| P3 | campaign controls, `linux2`, `linux3` against their baselines | 0 verdict changes, 0 disagreements |
| P4 | KDAL's CI with its SDK pin moved (KUnit in QEMU) | 6 suites, 42 cases pass |
| P5 | the board kit from `main` after the merge | built and published private, KIT.json naming `linux-6.18-9` |

## Results (pull request #311)

| Row | Result |
| - | - |
| P1 | holds: "OK: SDK built from ELMOS 5fc614f, run 9", pulled by digest `484938e3...` (CI 50514699693) [F] |
| P2 | holds: every CI job passes; both Linux boots print "Linux version 6.18.0" and KDAL's demand [F] |
| P3 | holds: controls 6 of 6, `linux2` 3 of 3, `linux3` 6 of 6, 0 verdict changes, 0 disagreements (runs 50514697030, 50514698917, 50514700792) [F] |
| P4 | holds: kdal #78, KUnit 6 suites, 42 cases pass on the run 9 kernel (run 50514712652) [F] |
| P5 | the board kit job on this pull request built and tried the kit with `linux-6.18-9` (run 50514699655); the private publish follows from `main` [F] |
