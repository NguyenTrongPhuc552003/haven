# The board kit's device-tree inputs, cached (A3-X2, 2026-12-21)

**[F]** observed, **[S]** source, **[P]** proposal.

**The problem.** The board kit job fetches 13 Linux v7.3 files from
raw.githubusercontent.com on every run (`tools/board/fetch-dts.sh`, K3 of
20261217-board-kit). On 2026-12-21 the pull request runs of
20261221-ci-pipefail failed twice in that step with HTTP 429 and passed on
rerun [F]; `curl --retry 3` waits 1, 2 and 4 seconds, too short for a rate
limit [S].

**The change [P].** `actions/cache` keeps `build/dts`, keyed on the hash of
`fetch-dts.sh` (its commit and sums live there, so a new pin is a new key).
The script already skips a file that is present; every file, cached or
fetched, is still checked against the SHA-256 list, so a bad cache fails
the step and never reaches the kit. A fetch is retried 5 times, 10 seconds
apart, and the script prints how many files it fetched.

| Row | Check | Expected | Result |
|---|---|---|---|
| D1 | the script on an empty directory, then again on the same one | 13 fetched, then 0 fetched; both checked | holds: "checked, 13 fetched" then "checked, 0 fetched" [F, local] |
| D2 | 13 files of the right names and wrong bytes in the directory (a bad cache) | no fetch; `sha256sum -c` fails the script | holds: 13 FAILED, exit 1 [F, local] |
| D3 | the board kit on the pull request (first run saves the cache), then on `main` | passes; a later run logs a cache hit and "0 fetched" | holds on the pull request: run 50833343734, first attempt "Cache not found", "13 fetched", "Cache saved"; the job rerun "Cache hit", "0 fetched", passed [F]. A pull request's cache is not visible to `main`, so the first run on `main` fetches once and saves its own |
