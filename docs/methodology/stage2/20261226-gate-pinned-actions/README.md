# Actions pinned by commit in jobs that can write (A4-X1, 2026-12-26)

**[F]** observed, **[I]** inference, **[P]** proposal.

**The problem [F].** The fourth audit (2026-12-26) found jobs whose
`GITHUB_TOKEN` can write (publish the SDK, a release, a board kit, re-run
workflows) running actions by tag: `actions/checkout@v4`, `@v7`,
`setup-go@v7`, `cache@v4`, `setup-node@v4`, `upload-artifact@v4`,
`download-artifact@v4`. A tag can be moved to other code, which then runs
with the token. A3-E14 had pinned `setup-oras` by commit only.

**The change [P].**

- The quality gate's `workflows` rule (`tools/gate/rules.py`) adds
  `unpinned-action`, MAJOR: in a job whose token can write (the job's
  `permissions`, else the workflow's; none at all counts as write, since
  the default comes from a repository setting the gate cannot read), a step
  `uses:` or a reusable workflow not pinned by a 40-digit commit. Local
  `./` actions and `docker://` images are left alone.
- Every action in the workflows it flags is pinned, with the release as a
  comment. Commits from `git ls-remote --tags` on 2026-12-26 (the tag's
  commit, `^{}` for an annotated tag):

| Action | Tag | Commit | Release |
|---|---|---|---|
| actions/checkout | v7 | 3d3c42e5aac5ba805825da76410c181273ba90b1 | v7.0.1 |
| actions/checkout | v4 | 11d5960a326750d5838078e36cf38b85af677262 | v4.4.0 |
| actions/setup-go | v7 | d8cbb8045d7f43706b9177cceb36c1f91a6644d5 | v7.1.0 |
| actions/cache | v4 | 0057852bfaa89a56745cba8c7296529d2fc39830 | v4.3.0 |
| actions/setup-node | v4 | 49933ea5288caeca8642d1e84afbd3f7d6820020 | v4.4.0 |
| actions/upload-artifact | v4 | ea165f8d65b6e75b540449e92b4886f43607fa02 | v4.6.2 |
| actions/download-artifact | v4 | d3f86a106a0bac45b974a628896c90dbdf5c8093 | v4.3.0 |

- Pinned here: `board-kit.yml`, `r1-demo.yml`, `try-release.yml`,
  `runner-retry.yml`. In ELMOS (`sdk.yml`, `demo-release.yml`,
  `release.yml`, `runner-retry.yml`) and KDAL (`release.yml`,
  `runner-retry.yml`) by their own pull requests, then their gate's engine
  pin moves to the commit with the rule, as for the pipefail rule.
- Read-only jobs keep tags: a moved tag there cannot publish anything.

| Row | Check | Expected | Result |
|---|---|---|---|
| P1 | test-only commit | the four cases that should be found fail; the negative controls (read token, pinned, local, docker) pass | **holds**: 4 failed, 7 passed of the Workflows tests [F, local] |
| P2 | the rule | `test_gate.py` passes | **holds**: 45 passed, 1 skipped [F, local] |
| P3 | the rule over the three repositories, with ELMOS's `sdk.yml` and `demo-release.yml` already pinned | the rest of the A4 list and anything it missed | 13 findings in 8 files: the other four of A4 (`board-kit.yml`, `r1-demo.yml`, `try-release.yml`, KDAL's `release.yml`) and four the audit missed, ELMOS's `release.yml` and `runner-retry.yml` in all three repositories (`actions: write`) [F, local] |
| P4 | after the pins | 0 findings | **holds**: 0 in the three repositories [F, local] |
| P5 | the gate in CI on this pull request | passes | **holds**: haven #323 ci run 51955856278 [F] |
