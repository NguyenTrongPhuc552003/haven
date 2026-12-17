# Haven Release Process

**Project:** Haven - Static Partition Hypervisor for AMP  
**Applies to:** All releases from v0.6.0 onwards  
**Audience:** Maintainers with push access to `main`  
**Last updated:** 2026-12-17

---

## Overview

This document describes the end-to-end process for preparing, validating, and
tagging a Haven release. CI builds every release artefact on request
(section 4); the owner publishes. The local release script
(`scripts/release.sh`) was retired on 2026-12-17: it wrote PASS for checks
that had not run, and CI did not use it.

A Haven release progresses through four stages:

```
1. Pre-release checklist  -->  2. CI builds a draft  -->  3. PR merge  -->  4. Post-release
```

---

## 1. Release Types

| Type                 | Description                                                         | Branch strategy                                        | Version bump        |
| -------------------- | ------------------------------------------------------------------- | ------------------------------------------------------ | ------------------- |
| **Patch**            | Bug fixes, documentation updates only                               | `fix/<topic>` → `main`                                 | `0.6.x` → `0.6.x+1` |
| **Minor**            | New features that do not break existing API or isolation guarantees | `feat/<topic>` → `main`                                | `0.6.x` → `0.7.0`   |
| **Major**            | Breaking changes, TCB interface changes, or new platform targets    | `feat/<topic>` → `main` with Isolation Guardian review | `0.x.0` → `1.0.0`   |
| **Thesis milestone** | Release tied to a thesis chapter claim                              | Milestone branches → `main`                            | As appropriate      |

---

## 2. Pre-Release Checklist

Complete this checklist before requesting the CI build (section 4).

### 2.1 Code quality

```
[ ] All CI jobs green on the release commit (ci.yml, including "quality gate")
[ ] No open Blocker-class findings in static analysis (STATIC_ANALYSIS_POLICY.md)
[ ] All MISRA deviations documented in MISRA_DEVIATION_RECORD.md
[ ] Isolation Guardian sign-off obtained for any TCB changes (if applicable)
```

### 2.2 Version files

```
[ ] VERSION file updated to the new version string (no trailing whitespace or newline)
[ ] CMakeLists.txt project(VERSION ...) matches VERSION file
[ ] CHANGELOG.md has an entry for the new version with a date and summary
[ ] README.md version badge (if present) updated
```

### 2.3 Documentation

```
[ ] docs/roadmap/DESCRIPTION.md Part 9 tracker updated with completed milestone PRs
[ ] docs/roadmap/MILESTONES.md milestones table reflects current completion state
[ ] docs/methodology/CHAPTER_TRACEABILITY.md: all closed milestones have evidence paths
[ ] API documentation updated if any public symbols changed
```

### 2.4 Evidence

```
[ ] cmake --preset host-tests && cmake --build build-host passes cleanly
[ ] ctest --test-dir build-host --output-on-failure: 0 failures
[ ] QEMU smoke test passes: ./scripts/qemu/qemu-smoke.sh
[ ] build/benchmarks/*.json files are up to date (run benchmark suite)
[ ] build/evidence/summary.json present with current git SHA
```

---

## 3. Version Bump Procedure

### 3.1 Update VERSION

```bash
echo "0.7.0" > VERSION     # example: bumping to 0.7.0
```

### 3.2 Update CMakeLists.txt

```cmake
project(haven
  VERSION 0.7.0             # match VERSION file
  ...
)
```

### 3.3 Update CHANGELOG.md

Add a new section above the previous latest release:

```markdown
## [0.7.0] - YYYY-MM-DD

### Added
- <summary of new features>

### Fixed
- <summary of fixes>

### Changed
- <summary of changes>
```

### 3.4 Commit the version bump

```bash
git add VERSION CMakeLists.txt CHANGELOG.md
git commit -m "chore: bump the version to 0.7.0"
```

---

## 4. Building the Release in CI

Release artefacts are built by CI from a pushed commit, never on a
workstation, so what is published is what CI tested:

- `.github/workflows/try-release.yml` (on request, input `tag`): builds the
  try bundle, checks that its image is the checkout's and that nothing
  private is in it, and creates a **draft** pre-release; jobs on Linux and
  macOS run the bundle from the draft and write their results into it.
- `.github/workflows/board-kit.yml` (on request from `main`, input
  `publish`): builds the board kit, checks `SHA256SUMS` and tries it in
  QEMU's UEFI Shell, and pushes it as a **private** GHCR package.

Neither workflow publishes a release or makes a package public: the owner
reviews the draft and publishes it. If a job fails, fix the cause and
request a new build; do not publish a draft whose jobs did not all pass.

---

## 5. Git Tag Policy

All releases must be tagged with a signed or lightweight tag:

```bash
# Lightweight tag
git tag v0.7.0

# Signed tag (recommended for major releases)
git tag -s v0.7.0 -m "Haven v0.7.0"

# Push tag
git push origin v0.7.0
```

**Tag format:** `v<major>.<minor>.<patch>` (semver, prefixed with `v`).

Tags are **permanent** - do not delete or move a tag that has been pushed to `origin`.
If a release tag is incorrect, create a new patch version and tag.

---

## 6. Post-Release Actions

After the release tag is pushed:

```
[ ] Create a GitHub release from the tag with the CHANGELOG.md entry as body
[ ] Check that the draft's assets are the ones CI built (its SHA256SUMS)
[ ] Update docs/roadmap/MILESTONES.md: set milestone as ✅ with release tag
[ ] Update the website (haven-docs repository) with the new version if applicable
[ ] Announce on project channel / thesis supervisor (if milestone release)
```

---

## 7. Hotfix Process

For critical fixes to a released version:

1. Branch from the release tag: `git checkout -b fix/critical-bug v0.7.0`
2. Apply the fix with a minimal commit
3. Run the pre-release checklist (Section 2)
4. Bump to `0.7.1` (Section 3)
5. Open a PR to `main` (do not cherry-pick; re-apply the fix to `main` separately)
6. After merge: tag `v0.7.1` and push
7. If the fix applies to `main` as well, open a separate PR

---

## 8. Rollback Policy

If a release is found to be defective after tagging:

1. **Do not** delete the tag - create a new patch release with the fix instead
2. Document the defect in CHANGELOG.md under a new `## [0.7.1]` section
3. If the defect is in an isolation-critical path, trigger an Isolation Guardian review
4. If thesis evidence was based on the defective version, record a known gap in
   `docs/methodology/CHAPTER_TRACEABILITY.md`

---

## 9. Release History Quick Reference

| Version   | Date    | Key changes                                           | Tag        |
| --------- | ------- | ----------------------------------------------------- | ---------- |
| 0.1.0-dev | 2024-xx | Initial CI/CD, core contracts                         | v0.1.0-dev |
| 0.4.0     | 2024-xx | SMMU coverage, EL2 exceptions, benchmarks             | v0.4.0     |
| 0.5.0     | 2024-xx | QEMU two-partition demo, IRQ injection                | v0.5.0     |
| 0.6.0     | 2024-xx | Secondary CPU, FreeRTOS context, static analysis gate | v0.6.0     |
| 0.6.1     | 2025-xx | CMake migration, benchmark baseline, evidence CI      | v0.6.1     |

*Update this table at each release.*
