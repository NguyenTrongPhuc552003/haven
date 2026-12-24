# The pipefail rule in the quality gate (2026-12-25)

**[F]** observed, **[S]** source, **[P]** proposal.

**The problem.** GitHub runs a `run` step with no `shell` as
`bash -e {0}`: without `pipefail`, a command that fails before a pipe does
not fail the step [S]. The audit of 2026-12-21 found 33 such steps in
HAVEN, KDAL and ELMOS, some in the gates of the demo releases (A3-X1); they
were fixed (haven #318, kdal #81, elmos #75) by `defaults: run: shell:
bash`. Nothing stopped a new one.

**The change [P].** The engine gets a `workflows` rule (`rules.scan_workflow`,
runner `tools.workflows`): each `run` step of `.github/workflows/*.yml` and
`.github/actions/*/action.yml` whose shell, the step's own, else the job's
default, else the workflow's, is GitHub's default or `sh` and whose script
has a pipe outside quotes and comments is MAJOR. `shell: bash`, a shell
string with `pipefail`, a script that sets it, and non-POSIX shells (`pwsh`,
`python`) pass. PyYAML parses the files; `gate-tools` installs
`python3-yaml`. HAVEN's profile runs the rule in pre-push, ci and deep;
KDAL and ELMOS take it when they move their engine pin.

| Row | Check | Expected | Result |
|---|---|---|---|
| G1 | unit tests `Workflows` in `tools/gate/test_gate.py`: a default-shell pipe is MAJOR at its line; `shell: bash` (step, job or workflow), a pipefail shell string, `pwsh`, quoted pipes, `\|\|` and comments pass; a composite action under `sh` is MAJOR | as listed | holds: 41 tests OK, 1 skipped [F, local] |
| G2 | the rule over the three repositories' workflows and actions at `main` | 0 findings (after A3-X1) | holds: 0, 0, 0 [F, local] |
| G3 | HAVEN's `ci.yml` with its `defaults: run: shell: bash` removed (in memory) | findings, the first at the first piped step | holds: 4 findings, the first `ci.yml:40` in job `changes` [F, local] |
| G4 | HAVEN's CI on the pull request: `quality gate` with the rule | passes, the rule ran (no missing-tool line for pyyaml) | holds: gate ci PASS, no missing-tool line; `python3-yaml` installed by gate-tools [F] |
| G5 | KDAL and ELMOS on a pull request that moves their engine pin to this commit and adds `workflows` to their stages | passes | open until those pull requests (after this merge) |
