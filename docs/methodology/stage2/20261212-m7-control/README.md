# Does the M7 probe failure on control C2-V3-C7 come back? (check)

**Status:** design and expectations, 2026-12-12, before the run.
Owner-approved 2026-12-12: "Approve" (re-run the control case 25 times to
see whether the EL3 read-back error happens again). Labels as in
`../20261206-stop-log/`.

## The question

In `../20261206-stop-log/` (L4), the first attempt of the 99-case
campaign gave the control C2-V3-C7 (no change to HAVEN's behaviour)
"M7 error: probe failure: exit 2": read-back under TF-A through EL3
(`readback.py --tfa --el3`) exited 2 without naming a probe failure; the
re-run of the same shard at the same commit gave "pass" [F]. Exit 2 is
read-back's "could not judge" (`run_case.py`, `m6_verdict`) [F].

## Run

`c7x25.json` (kept here): C2-V3-C7 of `v20-s1.json` 25 times under the
names C2-V3-C7-r01 to r25, with its expectations; `campaign.yml` at
`main`, scenario `boot`, two shards. All methods run, as in the campaign;
M7 is the row.

| Row | Check | Expected |
| - | - | - |
| R1 | M7 on 25 runs of the control | "pass" in at least 24 of 25 [P]: the error was transient |
| R2 | if M7 errors again | the case's job log and read-back's `probe_failure` (if any) are recorded; a second error makes it a known flake of the EL3 path with its own record |
| R3 | the other methods | the verdicts of C2-V3-C7 in the 99-case runs at the same scenario, in all 25 |
