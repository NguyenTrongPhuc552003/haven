# Independent review R4, the HAVEN findings (2026-12-26)

**[F]** observed, **[S]** read in the code, **[P]** proposal.

An independent review of the code since the third audit (R4, recorded
with the fourth audit in the ecosystem's stabilization register) found
three HAVEN defects, all in CI and the gate.

| ID | Defect | Fix [P] |
|---|---|---|
| R4-5 | the gate's pipefail rule (20261225-gate-pipefail) skipped a step whose script held the word "pipefail" anywhere (a comment, `set +o pipefail`, a `set -o pipefail` after the pipe) and any shell given as a path (`/bin/bash -e {0}`) [F] | the script is read in order: only a `set` command turns pipefail on or off, and a pipe while it is off is MAJOR; a path to bash or sh is a POSIX shell, with pipefail only when it says so |
| R4-6 | `try-release.yml`: "a release for $TAG exists" was tested inside an `if` pipeline, so a failing `gh api` read as "no release" and the job went on to a second draft [S] | the list into a variable first (errexit applies), then the match |
| R4-9 | `try-release.yml`: under `shell: bash` a failing `gh api` in the draft lookup ended the step on the first of ten tries [S] | `\|\| id=` inside the loop |

| Row | Check | Expected | Result |
|---|---|---|---|
| H1 | test-only commit | the comment, `set +o`, set-after-pipe, on-then-off and path cases fail at main | **holds**: 2 tests failed (4 scripts, 1 shell), the guarded cases passed [F, local] |
| H2 | the rule | `test_gate.py` passes | **holds**: 48 passed, 1 skipped [F, local] |
| H3 | the rule over the three repositories' workflows | no finding (no live step has the forms it now sees) | **holds**: 0 findings [F, local] |
| H4 | R4-6 and R4-9 in a shell under `bash -eo pipefail` with `gh` stubbed to fail | the guard ends the step; the lookup tries all ten times | **holds** (the same change and simulation as ELMOS, docs/developer/r4-elmos-20261226.md, V4, V5) [F, local] |
| H5 | the gate in CI on this pull request | passes | **holds**: haven #324 ci run 51960195561 [F] |
