# The ecosystem canary (2026-12-25)

**[F]** observed, **[S]** source, **[P]** proposal.

**Why.** HAVEN's CI tests HAVEN with the KDAL commit and the ELMOS SDK
build pinned in `ecosystem.lock.json`, which is right for a reproducible
result and blind to what comes next: KDAL's main and new SDK builds move
on, and a break between them shows only on the day someone moves a pin
(the next move is planned for 2027-01-04, with kdal #79 to #84 in it).

**The change [P].** `.github/workflows/canary.yml`, weekly (Thursdays)
and on request: it reads KDAL's `main` head (`git ls-remote`) and the
newest `linux-6.18-N` tag of the SDK package, pulls that build, rewrites
the lock in its own checkout (`ecosystem.py set-heads`, which prints each
pin beside the canary's value and marks the ones that moved) and runs what
CI's `linux-partition` job runs: kdal.ko built against that kernel, Linux
in partition A on 2 and 3 vCPUs, the UART check and the demand check.
`ecosystem.py newest-tag` picks the tag; both commands have unit tests.
Nothing is committed; not a required check.

| Row | Check | Expected | Result |
|---|---|---|---|
| C1 | unit tests `Canary` in `scripts/ci/test_ecosystem.py` | the newest tag of the series only; the lock rewritten with the new pins and the old ones printed; a branch name refused | holds: 10 tests OK [F, local] |
| C2 | `ecosystem.py check-workflow` over every workflow and action with `canary.yml` | OK, no pinned literal in it | holds: 16 files, 6 jobs on ubuntu-24.04 [F, local] |
| C3 | the canary on this pull request (it also runs on a pull request that changes it) | KDAL moved (main is ahead of the pin by kdal #79 to #84), the SDK tag the pinned `linux-6.18-9` unless a newer build exists; boots and checks pass | |
