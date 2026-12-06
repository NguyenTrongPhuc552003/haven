# R1 demo bundle: every scene's inputs built and checked by CI

Owner-approved 2026-11-15 (the R1 demo plan, preparation step "a CI job
that builds the demo bundle and checks every scene's markers"). Design and
expectations before code. Labels: **[F]** fact, **[O]** observation,
**[I]** inference, **[P]** proposal.

## Problem

- [F] The R1 demo (end of January 2027) runs live on the owner's Mac:
  scenes A to C are the try bundle (published as `try-20261115.1`, E7);
  scene D is Linux with KDAL in partition A on 2 and 3 vCPUs, which today
  runs only in CI (`linux-partition` job), because it needs the private
  ELMOS SDK kernel and `kdal.ko` built against it.
- [F] The live demo uses Homebrew's QEMU on the Mac (11.1.3 now); CI's
  Linux job uses Ubuntu's QEMU 8.2.2. [I] Scene D has never run on the QEMU
  the demo will use.
- [F] The SDK kernel is a private package (owner's choice, 2026-11-09), so
  scene D's inputs must not become public.

## Design

1. **One boot loop.** QEMU's free boot with its stop condition (wait for
   "partition stopped by PSCI" or "EL2 FATAL", then stop QEMU) moves from
   `20261108-multi-vcpu/run_smp1.py` into `scripts/qemu/free_boot.py`
   (standard library only); `run_smp1.py` builds the QEMU command and calls
   it, so `run_n.py`, the CI job and the stress workflow are unchanged.
2. **The bundle** (`scripts/release/make-demo-bundle.py`): the try bundle
   archive (from the published release, checked against its
   `SHA256SUMS`); for N = 2 and N = 3 HAVEN's `haven.bin` and `guest_b.bin`,
   partition A's DTB and the QEMU command as JSON with file names only; the
   SDK kernel `Image`, the initramfs (KDAL's `/init` and `kdal.ko`); the
   boot loop, `linux-partition-check.py` and a runner `run-scene-d.py`; a
   copy of `ecosystem.lock.json` (scene E); `MANIFEST.sha256` over every
   file.
3. **`.github/workflows/r1-demo.yml`** (`workflow_dispatch`, input `tag`,
   form `r1-demo-YYYYMMDD[.N]`, and `try-tag`, default `try-20261115.1`):
   - **build** (pinned runner, the `linux-partition` setup action): makes
     the bundle, runs scene D from the bundle's own files on Ubuntu's QEMU,
     and creates a **draft** release titled `... [private: do not
     publish]` with the bundle. The draft is the private channel; it is
     never published.
   - **test-macos** (`macos-15`, Homebrew QEMU and dtc): scenes A to C with
     the published try release (the E7 test action), scene D from the
     draft's bundle.
   - **mark**: writes both results into the draft's notes.
   Nothing publishes a release, uploads an Actions artifact or deletes
   anything.

## Expectations

| Row | Check | Expected |
| - | - | - |
| D1 | build: the bundle | every file of design item 2 present and listed in `MANIFEST.sha256`; the try archive's SHA-256 equals the release's `SHA256SUMS` |
| D2 | build: scene D from the bundle, Ubuntu's QEMU 8.2.2 | `linux-partition-check`: N = 2 and N = 3 OK (the CI job's markers) |
| D3 | test-macos: scenes A to C, Homebrew QEMU | as E7 T5: both partition checks PASS, step 2 clean, the EL2 finding in step 3 |
| D4 | test-macos: scene D from the draft, Homebrew QEMU (11.x predicted) | N = 2 and N = 3 OK. Prediction with low confidence: QEMU 9.2 and later emulate the SMMU stage HAVEN uses, so partition A's DMA grant is given where 8.2.2 withholds it; the markers checked do not depend on it |
| D5 | the draft | `draft: true`, no Git tag, title ends `[private: do not publish]`; no Actions artifact for the run |
| D6 | after design item 1 | the `linux-partition` CI job passes and prints the same 16 result lines as before (apart from timestamps and interrupt counts) |
| D7 | the whole run | under 25 minutes |

Not shown by this record: that the bundle runs on the owner's Mac itself
(the rehearsals in January do that), or on an Intel Mac.

## Results (haven #139; run 43721059747 at `29d1afa`, draft `r1-demo-20261115`)

| Row | Observed | Verdict |
| - | - | - |
| D1 | `haven-r1-demo-v0.6.0-435-g29d1afa.tar.gz`, 15,281,672 bytes; every file of design item 2 present; `MANIFEST.sha256` checked after unpacking (build and macOS); the try archive `haven-try-v0.6.0-425-g13dd128.tar.gz: OK` against the release's `SHA256SUMS` | holds |
| D2 | Ubuntu, QEMU 8.2.2, from the bundle: `N = 2: OK (5 markers)`, `N = 3: OK (6 markers)` | holds |
| D3 | macOS, QEMU 11.1.3: both partition checks PASS, step 2 `RESULT enforced state matches the grant`, step 3 the EL2 finding (`RESULT 1 finding(s)`) | holds |
| D4 | macOS, QEMU 11.1.3, from the draft: `N = 2: OK (5 markers)`, `N = 3: OK (6 markers)` | holds: scene D runs on the QEMU the demo uses |
| D5 | draft 446095445, `draft: true`, title `... [private: do not publish]`; no `r1-demo` Git tag; no Actions artifact | holds |
| D6 | the `linux-partition` job on `main` after #139: the same 16 result lines as before (kernel timestamps and interrupt counts removed) | holds |
| D7 | 2 min 59 s (13:50:04 to 13:53:03 UTC) | holds |

**For the owner [P].** Working rule 2 of `PLAN-2027.md` keeps CI outputs in
private GHCR packages; this design used a never-published draft release,
as E7 did for a bundle meant for publication. Both are private (a draft
is visible only with write access), but the draft is not the mechanism
the rule names and drafts collect in the release list. Proposed: the next
run pushes the bundle as a private package (`oras push`, as ELMOS does
for the SDK) instead of a draft, after the owner's choice.

## Amendment: a private GHCR package instead of the draft (2026-11-19, before code)

Owner's choice (2026-11-19): the bundle follows working rule 2. Design:
the build job pushes the bundle with `oras` as
`ghcr.io/nguyentrongphuc552003/haven-r1-demo:<tag>` (the SDK's way); the
macOS job pulls it by digest; the results go to the run's summary instead
of a draft's notes; no release is created. The `tag` input keeps its form
(`r1-demo-YYYYMMDD[.N]`) and a tag that exists in the package is refused.
Draft `r1-demo-20261115` stays until the owner deletes it.

| Row | Check | Expected |
| - | - | - |
| D8 | the push | the package version exists under the tag; its digest is the one the macOS job pulls |
| D9 | privacy | an `oras manifest fetch` without credentials is refused (the package is private); the job fails if it is not |
| D10 | the rerun | D1 to D4 hold as before; no release, draft or Git tag is created |

## Results of the amendment (run 44371877959 at `01e9eaa`, 2026-11-19)

| Row | Observed | Verdict |
| - | - | - |
| D8 | pushed as `ghcr.io/nguyentrongphuc552003/haven-r1-demo:r1-demo-20261119`, digest `sha256:8e5848835a5085ca6bc682ac35a08bd82916da15caba43036a079b906a5640d8` | holds |
| D9 | the anonymous fetch **succeeded**: the job failed with "the package can be fetched without credentials: it is public"; confirmed from the Mac without credentials (HTTP 200 for the manifest, against HTTP 403 for `elmos-sdk`) | **fails**: the package is public, with the private SDK kernel in it |
| D10 | not shown: the macOS job was skipped after the failure | not shown |

[O] The bundle, with the SDK kernel, was publicly downloadable from the
push until the owner changed or deleted the package (owner informed at
once; changing a package's visibility or deleting it is the owner's).
[I] A package created by this public repository's workflow is public:
working rule 2's "private by default" does not hold here (the ELMOS SDK
package is private because the owner set it so, 2026-11-09). The check
ran after the push, so it could only report the exposure, not prevent it.

## Amendment 2: the visibility probe comes first (before code)

The build job first pushes a probe (a one-line text file, nothing private)
to the fixed tag `visibility-probe`, logs out and fetches it without
credentials; only if that fetch is refused does it push the bundle. The
check after the push stays.

| Row | Check | Expected |
| - | - | - |
| D11 | a run while the package is public (seeded: the probe check alone, before the owner's fix) | the job stops before the bundle is pushed; only the probe is in the package |
| D12 | a run after the owner set the package private | probe refused anonymously, bundle pushed, D9 holds, D1 to D4 hold |

## Results of amendment 2 (2026-11-19)

| Row | Run | Result | Evidence |
| - | - | - | - |
| D11 | 44388982077, tag `r1-demo-20261119.1`, after the owner deleted the public package | **holds** | the probe recreated the package as public, the job stopped with `FAIL: ... is public; nothing else is pushed until the owner makes it private`, and the publish step was skipped; scene D had passed on Ubuntu's QEMU before [F] |
| D12 | 44530897316, tag `r1-demo-20261119.2`, after the owner set the package private | **holds** | `probe refused without credentials: the package is private`; the bundle pushed; `anonymous fetch refused, as expected` (D9); Ubuntu QEMU 8.2.2 scene D: N = 2 OK (5 markers), N = 3 OK (6 markers); macOS QEMU 11.1.3: scenes A to C (partition checks 2 of 2, step 2 matches the grant, step 3 one EL2 finding as planted), scene D N = 2 and 3 OK [F] |

The package `haven-r1-demo` is private and holds the probe and
`r1-demo-20261119.2`. The draft release `r1-demo-20261115` from before the
GHCR move is the owner's to delete.

## December re-run (2026-12-05, expectations before the run)

`R1-DEMO.md` (records) plans "early December: a CI job that builds the
demo bundle and checks every scene's markers". The job exists (above);
its last run was at `255fb3d` (2026-11-19). Since then HAVEN gained
partition B's second vCPU, the ready-after-setup and failed-setup reports,
read-back v20 to v22 and the per-CPU lifecycle state [F]. The `linux-
partition` job runs scene D's markers on Ubuntu's QEMU on every pull
request; nothing has run scene D on Homebrew's QEMU since 2026-11-19 [F].
Owner-approved 2026-12-05: "the R1 supervisor demo path".

Run: `r1-demo.yml` at `main` after this section merges, tag
`r1-demo-20261205`, try release `try-20261115.1` (the default).

| Row | Check | Expected |
| - | - | - |
| J1 | the package (D1, D8, D9, D12) | the probe is refused without credentials, the bundle is pushed, the anonymous fetch of it is refused, `MANIFEST.sha256` checks on both runners |
| J2 | scene D on Ubuntu's QEMU (D2) | N = 2 and N = 3 OK |
| J3 | scenes A to C on Homebrew's QEMU (D3) | as on 2026-11-19: both partition checks PASS, step 2 matches the grant, step 3 one EL2 finding. The try release is fixed, so only the runner's QEMU can change this; its version is recorded |
| J4 | scene D on Homebrew's QEMU at today's `main` (D4) | N = 2 and N = 3 OK |
| J5 | side effects and time (D5, D7, D10) | no release, draft or Git tag; under 25 minutes, not counting time waiting for a macOS runner |

If the macOS job is not given a runner ("not acquired"), it is re-run
once and that is recorded (`patterns/ci-macos-runner-capacity.md` in the
records).

What this does not show: scenes A to C run the try release of 2026-11-15,
whose read-back is the version of that day, not v22; the live demo would
show the older read-back unless a newer try release is published before
the freeze. That is a choice for the owner, recorded with the results.

## Results of the December re-run (2026-12-05)

Run 47476158973 at `7bc557b` (`main` with the expectations above), tag
`r1-demo-20261205`, try release `try-20261115.1`. The macOS job got a
runner at once (no re-run).

| Row | Result | Evidence |
| - | - | - |
| J1 | **Holds** | `probe refused without credentials: the package is private`; bundle `haven-r1-demo-v0.6.0-731-g7bc557b.tar.gz` pushed; `anonymous fetch refused, as expected`; `MANIFEST: 16 files OK` on Ubuntu and `shasum -c` of the same on macOS; the try archive `OK` against its `SHA256SUMS` on both [F] |
| J2 | **Holds** | Ubuntu, QEMU 8.2.2: `N = 2: OK (5 markers)`, `N = 3: OK (6 markers)` [F] |
| J3 | **Holds** | macOS, QEMU 11.1.3 (unchanged since 2026-11-19): partition checks PASS 2 of 2; step 2 `RESULT enforced state matches the grant`; step 3 `RESULT 1 finding(s)`, the EL2 finding [F] |
| J4 | **Holds** | macOS, QEMU 11.1.3, from the bundle built at `7bc557b`: `N = 2: OK (5 markers)`, `N = 3: OK (6 markers)` [F] |
| J5 | **Holds** | no release or draft created (the release list is `try-20261115.1` and `v0.6.0`), no `r1-demo` Git tag; 3 min 16 s (03:59:03 to 04:02:19 UTC) [F] |

Every scene still runs from CI-built inputs on the QEMU the live demo
uses, at today's `main`. Open for the owner [P]: scenes A to C show the
read-back of 2026-11-15. A try release built at the demo's freeze commit
(`try-release.yml`, a draft the owner publishes) would make scenes B and C
show the read-back the thesis evaluates (v22 or later).

## A try release for the demo (2026-12-05, expectations before the run)

Owner, 2026-12-05, on a try release at the freeze: "Approve, it's up to u
so just do it by your way efficiently". The try bundle has not been built
since `try-20261115.1` and no pull-request job builds it [F], so a release
built only at the freeze could fail with no time to fix it. The release is
built now, from today's `main`, so the January rehearsals already run the
current read-back; at the freeze another one is cut only if read-back or
the bundle changed after it.

Run: `try-release.yml` at `main`, tag `try-20261205`; then the draft is
published as a pre-release (owner-approved above); then `r1-demo.yml` at
`main` with `try-tag` `try-20261205`.

| Row | Check | Expected |
| - | - | - |
| K1 | the try release run | T1 to T6 as in `../20261113-e7-releases/`: the bundle's image is the checkout's, nothing private in the assets, a draft, both test jobs pass (QEMU 8.2.2 not strict, Homebrew QEMU strict) |
| K2 | what try.sh prints | both partition checks PASS; step 2 "RESULT enforced state matches the grant" on Homebrew's QEMU; step 3 has the EL2 finding. Step 3's finding count is not predicted [?]: read-back has gained rules since 2026-11-15, and the count is recorded |
| K3 | publishing | the release `try-20261205` is a public pre-release with a Git tag at the run's commit; `try-20261115.1` stays as it is |
| K4 | the demo bundle with it | `r1-demo.yml` with `try-tag` `try-20261205`: J1 to J5 hold as on 2026-12-05, step 3 with K2's count |

### First run: K1 does not hold (2026-12-05, before the fix)

Run 47531090777 at `c74b122`, tag `try-20261205` (left as a draft; it is
not published). The bundle built and passed T2 and T3; both test jobs
failed: try.sh's steps 2 and 3 stopped with "ModuleNotFoundError: No
module named 'platforms'", so neither printed a RESULT [F].
Cause: read-back v17 (2026-11-23) split its platform table into
`tools/readback/platforms.py`, and `make-try-bundle.sh` copies only
`readback.py` and `grant.py` [F]. No pull-request job builds the bundle,
so the break stayed hidden for 12 days [F]; building the release now,
not at the freeze, is what found it.

Fix [P]: the bundle copies each tool together with the modules it imports
from its own directory (`scripts/release/local_deps.py`), and a host test
on every pull request copies read-back that way into an empty directory
and runs it (`--help`), so a new module cannot be left out again.

| Row | Check | Expected |
| - | - | - |
| K1a | the fix | the host tests pass with the new test; the new test fails on the old copy list (shown in the test itself) |
| K1b | the re-run, tag `try-20261205.1` | K1 to K4 as above |

### Results of the re-run (2026-12-05)

Run 47531781072 at `866cb05` (`main` with the fix, #266), tag
`try-20261205.1`.

| Row | Result |
| - | - |
| K1a | **Holds.** The four new tests pass with the release tests (11); `test_the_old_copy_list_fails` shows the old list failing on `platforms` [F]. |
| K1b, K1 | **Holds.** The bundle built, its image is the checkout's, nothing private in the assets, a draft; both test jobs pass [F]. |
| K2 | **Holds.** Homebrew's QEMU 11.1.3 (strict): partition checks PASS 2 of 2; step 2 "RESULT enforced state matches the grant"; step 3 "RESULT 1 finding(s)", the EL2 finding. Ubuntu's QEMU 8.2.2 (not strict): PASS 2 of 2; step 2 "RESULT 3 finding(s)"; step 3 "RESULT 4 finding(s)", the EL2 finding among them [F]. Step 3's count on the demo's QEMU is 1, as with the 2026-11-15 release. |
| K3 | **Open: needs the owner.** Publishing the draft was refused from this session: from the cloud ("Creating, editing, or deleting releases is not permitted for this session type") and from the Mac by the agent's permission check [F]. The owner publishes `try-20261205.1` (Releases, edit the draft, untick "Set as a draft", keep "pre-release"). |
| K4 | **Open,** after K3. A dispatch with a malformed tag (`r1-demo-20261205b`, run 47532120024) stopped at the tag check, as designed [F]; nothing was built or pushed. |

The draft `try-20261205` of the first run stays a draft, unpublished;
deleting it is the owner's.

### K3 and K4 (2026-12-06)

| Row | Result |
| - | - |
| K3 | **Holds.** The owner published `try-20261205.1` (pre-release, tag at `866cb05`); `try-20261115.1` unchanged; the failed draft `try-20261205` is gone [F]. |
| K4 | **Holds.** Run 47621165382 at `f2e6557`, tag `r1-demo-20261206`, try tag `try-20261205.1`: the package probe refused without credentials and the anonymous fetch refused; `MANIFEST: 16 files OK`; Ubuntu's QEMU and Homebrew's QEMU 11.1.3 both N = 2 OK (5 markers) and N = 3 OK (6 markers); scenes A to C on 11.1.3: partition checks PASS 2 of 2, step 2 "RESULT enforced state matches the grant", step 3 "RESULT 1 finding(s)", the EL2 finding; 2 min 43 s [F]. The demo now runs the read-back the thesis evaluates. |
