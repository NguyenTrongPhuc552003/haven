# partition-b-check finds partition A's marker through interleaved UART output (design and expectations)

Finding R2-X4, seen while fixing the review of 2026-12-20. **[F]**
observed, **[P]** proposal or prediction.

## The problem [F]

On QEMU, partition A and HAVEN write the same PL011. In haven #314's CI
(`69ed374`, "Partition B under TF-A", `max`, two partition B vCPUs),
partition A's "IRQ test done" line and HAVEN's report of partition B's
denied read came at the same moment and mixed character by character:

    PAHAVEN: Denied stage-2 violation IPA=0x40000000 FAR=0x40000000 ESR=0x93c08006 cpu=2 n=1
    HAVEN: decoded: read 8 bRTytITION_A: IRQ test edone

`scripts/qemu/partition-b-check.py` looks for the exact string
`PARTITION_A: IRQ test done`, so it reported the marker MISSING and the
job failed, while partition B passed all its checks; the rerun passed.
The check measures UART timing there, not partition A.

## The change [P]

The marker is still looked for as is first. When absent, it is looked for
as an in-order subsequence of the log within its length plus 320
characters (two HAVEN lines) from any `P`; a find is reported as `ok (interleaved)`, so the
evidence shows it. Used by the check list and by the early-exit loop.

## Expectations

| Row | Check | Expected |
| - | - | - |
| I1 | a unit test with the two lines above | found, interleaved |
| I2 | a unit test with a log where partition A never printed it (the marker's words scattered over unrelated lines more than the window apart) | not found |
| I3 | a clean log | found, not interleaved |
| I4 | CI | passes; `test_check_exit.py` runs the new cases |

## Results

| Row | Result |
| - | - |
| I1 | holds: (found, interleaved) for the lines of haven #314's CI. A first window of four times the marker's length was too short: the interleaving spanned a whole HAVEN line, so the window became the marker's length plus 320 characters before the code was committed [F] |
| I2 | holds: not found with the words 400 characters apart [F] |
| I3 | holds [F] |
| I4 | see the pull request's CI |
