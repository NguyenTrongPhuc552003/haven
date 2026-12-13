# Does the EL1 boot protocol change N3-W1's rate of reaching the demand? (expectations)

Owner on 2026-12-13: "Approve, it's up to u" (the 25-run comparison
proposed in `../20261212-el1-boot-protocol/`, section "N3-W1 follows
timing, not v2").

## Question

N3-W1 (`linux3`, vCPU 2's virtual-timer route left out) gave M2 finding
and M5 error in 6 of 6 runs on builds before the EL1 boot protocol change,
and in 3 of 4 runs after it [F, the record above]. Is the after-rate
different, or was the one pass a timing sample?

## Method

`n3w1x25.json` (kept here): N3-W1 25 times, run by `campaign.yml` with
`scenario=linux3` and 5 shards, once on each build:

- before: `721eef2` (main before #282), with only this file added (branch
  `probe/n3w1-pre`, deleted after the run);
- after: this branch, from `main` at `4fca81a` (#282 merged).

Counted per build: runs where M2 and M5 pass (the boot reaches KDAL's
demand, the hot-plug lines and the stop line). Also noted: runs that print
"HOTPLUG-OFF ok" but miss the rest.

Decision rule, fixed before the runs: the rates differ only if a two-sided
Fisher exact test on the 2 x 2 table (pass or not, before or after) gives
p < 0.05. Otherwise the record says the change does not measurably move
N3-W1, and the campaign's single pass stays a timing sample.

## Expectations

| Row | Check | Expected |
| - | - | - |
| X1 | M1, M3, M4, M6 per run (`n3w1x25.json`'s expectations) | as expected in 25 of 25 per build: no disagreements |
| X2 | M2 and M5 pass, before | 0 to 3 of 25 [P, from 0 of 6] |
| X3 | M2 and M5 pass, after | 0 to 6 of 25 [P, from 1 of 4] |
| X4 | Fisher exact test, X2 against X3 | p >= 0.05: no measurable change [P] |
