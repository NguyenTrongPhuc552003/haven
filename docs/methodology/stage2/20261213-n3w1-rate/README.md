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

## Results (runs 49075628081 before, 49075629521 after)

| Row | Result |
| - | - |
| X1 | holds: 0 disagreements on each build; M1 finding, M3 pass, M4 n/a, M6 finding in 25 of 25 per build [F] |
| X2 | holds: before, M2 and M5 pass in 0 of 25; 2 of the 25 printed "HOTPLUG-OFF ok" and then missed the rest [F] |
| X3 | holds: after, M2 and M5 pass in 2 of 25; none of the other 23 printed "HOTPLUG-OFF ok" [F] |
| X4 | holds: Fisher exact test, 0 of 25 against 2 of 25, p = 0.49 [F] |

The EL1 boot protocol change does not measurably move N3-W1: the case
reaches KDAL's demand rarely on both builds, and the passes and the
partial hot-plug runs fall on either side [F]. Pooling every run so far
(0 of 31 before, 3 of 29 after) gives p = 0.11; the pooling was not fixed
before the runs, so it is reported only as an inference that a larger
sample would still be needed to show a difference [I]. The single pass in
the full campaign stays a timing sample, as the earlier record concluded.
For scoring, M2 and M5 of N3-W1 are timing-dependent and should not be
compared between builds; its M1, M3, M4 and M6 verdicts are stable.
