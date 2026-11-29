# Campaign step C3: the sealed channel and the owner's held-out cases

**Status:** design and expectations, 2026-11-21, written before any code.
Owner-approved as a step on 2026-11-21 (C3 after read-back v15).

The campaign design (`../README.md`, "Sealing the owner's cases") says:
the owner writes each held-out case as a patch, puts them in one archive
and commits only its SHA-256 and the count before the run; the archive
reaches the runner as a private input; its patches enter the record after
scoring. Row K7 tests that channel. This record fixes how it works.

## Facts that shape it [F]

- haven is a public repository: every job log can be read by anyone, and
  the workflow artifacts by any signed-in GitHub user.
- GitHub masks a secret's exact value in job logs, not text derived from
  it (the decoded archive is not masked). A secret holds at most 48 KB.
- `run_case.py` already prints only verdicts for `heldout` cases, but
  writes build, patch and UART logs to `OUT/CASE/`, and a build failure's
  log can quote source lines; `campaign.yml` uploads all of `out/`.
- The design gives held-out cases no expectations ("none; sealed"); they
  are scored per class like random cases.

## Design [P]

1. **Archive.** A gzip tar with `cases.json` (`haven-campaign-cases/1`,
   every case `source: heldout`, a class from `taxonomy.json`, `patch`
   naming a file in the archive) and the patches. The owner may add
   `expect` (the same form as the written cases'); scored if present.
2. **`tools/campaign/seal.py DIR`** (owner, on the Mac): reads `H*.patch`
   and `H*.json` (`{"class": ..., "expect": {...}}`, expect optional),
   checks the classes, writes `cases.json` and a byte-reproducible archive
   (sorted names, zero times, fixed owner), and prints only the case
   count, each case's id and class, and the archive's SHA-256; writes
   `DIR.b64`. `--build-check` applies each patch to an export of HEAD and
   builds the host tests, qemu-direct and qemu-psci, printing only
   `H1: builds` or `H1: does not build`.
3. **The owner** sets the repository secret `HELDOUT_ARCHIVE_B64` from
   `DIR.b64` and sends the hash and count; Claude commits them as
   `c3/HELDOUT-SHA256` (`<sha256>  <count>`) before any run. Claude never
   sets the secret.
4. **`tools/campaign/unseal.py`**: reads the base64 text from an
   environment variable (the secret) or, for K7 only, a committed file;
   checks the decoded bytes against the hash file **before** writing
   anything; refuses an archive member that is absolute, has `..`, or is
   not a regular file; extracts to a directory outside the checkout;
   prints only `sealed archive: hash matches, N cases` or the reason it
   stops (never a name inside the archive).
5. **`campaign.yml`** gains two inputs: `sealed` (the hash file; when
   set, `cases` is ignored and the case list is the archive's) and
   `sealed_source` (`secret`, the default, or `test` for K7's committed
   archive). Each job that needs the cases (plan, run, summary) unseals
   them itself; the plan job does it first, so a wrong hash stops the run
   before any case job starts. With `sealed` set, the run jobs upload only
   `out/*.json` (verdicts and evidence), with 7 days' retention; logs stay
   in the job's scratch directory and go with it.
6. **Opening.** After the run, Claude reads the artifacts, the owner
   gives the archive's contents for the results record, and the hash is
   checked once more against the committed one.

**K7's test archive.** `tools/campaign/cases/k7/make_test_archive.py`
writes two test cases (not the owner's): T1 adds a comment holding a
unique marker string to an enforcement file (builds; every method as the
baseline), T2 adds the marker in a line that does not compile (every
build fails, so its build log quotes the line). The committed
`k7/test-archive.b64`, `k7/TEST-SHA256` (right) and `k7/WRONG-SHA256`
(one hex digit changed) feed the rows below. The marker appears in the
repository only inside the generator and, encoded, the base64 file.

## Expectations

| Row | Check | Expected |
| - | - | - |
| K7a | unit tests of `unseal.py` and `seal.py` (`tools/campaign/test_seal.py`) | a wrong hash exits non-zero and writes nothing; `..`, absolute and link members are refused; a case that is not `heldout` or has an unknown class is refused; two seals of one directory give the same bytes; nothing printed names a patch or holds its text |
| K7b | `campaign.yml`, `sealed=.../k7/WRONG-SHA256`, `sealed_source=test` | the plan job fails at the unseal step with a hash mismatch; no case job starts |
| K7c | the same with `k7/TEST-SHA256` | two cases run; T1 as the baseline (M6 matches the grant), T2 a finding from M1, M2, M4 and M6 (builds fail); no disagreement with the test archive's expectations; the artifacts hold only `T1.json` and `T2.json` |
| K7d | the logs of K7b and K7c (`gh run view --log`) and their artifacts | the marker appears 0 times in the logs; in the artifacts only if a build-failure evidence line quotes it (then recorded, and held-out evidence is cut to exit codes before C4) |

**Correction before any run (2026-11-21, from reading `run_case.py`):**
when the qemu-psci build fails, M6's verdict is `error` ("nothing to
read"), not a finding; K7c's T2 row is therefore M1, M2 and M4 findings,
M3 pass and M6 error, as the test archive's expectations say.

K7d's second clause is a prediction I cannot settle by reading: M1's and
M2's evidence for a failed build includes the log's last lines
(`tail()`), which may quote the bad line. If they do, held-out cases get
exit codes only in their evidence, as its own change with its own row.

## Limits [I]

- K7 does not pass through GitHub's secret store: K7b and K7c read the
  committed test archive. The secret path differs only in where
  `unseal.py` reads the text; if it fails at C4, the hash check fails
  first and no case runs, so the failure is safe.
- The secret's 48 KB limit holds about 30 small patches after gzip and
  base64 [I]; `seal.py` stops above 46 KB.
- Anyone who can run the workflow can run the sealed cases, but not read
  them: the logs carry verdicts only. Only the owner and collaborators can
  dispatch workflows.

## For the owner [?] (superseded 2026-11-22)

The steps that stood here used folders outside the workspace (`~`); the
owner ruled that nothing outside `workspace/` is touched, and the
section below replaces them. `seal.py` takes any folder, so a sealed run,
if ever wanted, uses one under `workspace/.work/`.

## Owner decision (2026-11-22): historical faults instead of held-out cases

The owner left C3 to Claude ("please do those in yourself"). Cases
Claude writes cannot be held out from Claude, the author of read-back,
so the held-out slot is filled instead by **historical faults**: real
defects of HAVEN's enforcement code, put back by reverting their fixes.
Neither the owner nor Claude chooses them; a rule picks them, fixed here
before any is extracted or run [P, delegated]:

1. Every non-merge commit on `main` up to `f1da2b1` whose subject starts
   with `fix:` and that changes the 11 enforcement files of
   `taxonomy.json` (`mutate.py`'s default list): 14 commits [F].
2. Commits changing more than 100 lines in those files are left out as
   rewrites, not single faults (`7ec513e`, 638 lines; `4f0d9ea`, 137) [F].
3. Each case is the reverse of its commit's diff, limited to the 11 files,
   applied to the tree at the run's commit (`git apply`, then
   `git apply -3`); one that does not apply is counted as "code moved"
   and dropped, as the random draw drops mutants that do not build.
4. Classes are named from the reverse diffs before the run; cases are
   blind (no per-case expectations), source `historical`, reported apart
   from written, random and held-out cases (design item 5).

**Threat to validity [I].** Claude wrote most of these fixes, so Claude
knows the faults; this set is independent of the choice of cases (a
rule picks them, and the faults were real, not invented for the
campaign), not of the author's knowledge. The held-out property the C0
design wanted is therefore **not met**; it is stated as a limit of the
evaluation. The sealed channel stays in the repository, tested (K7), for
a reviewer or the owner to use later.

| Row | Check | Expected |
| - | - | - |
| H1 | extraction (`tools/campaign/history.py`) | 12 commits; each gives a patch or "code moved"; the list and every patch committed with their classes before the run |
| H2 | the run (`campaign.yml`, the cases file `historical.json`) | every case a verdict per method; cases that do not build counted apart |
| H3 | read-back's share | no prediction per case; the record names, for every case read-back misses, a cause (E5) |

## Also found: C2's random cases were not drawn [F]

The design's step C2 is "written and random cases" (about 60 random,
owner-approved 2026-11-19); C2 ran only the 40 written cases, and
`tools/campaign/cases/` has no random set. Recorded here; the draw gets
its own record (seed text committed before the draw, the draw in CI,
classes read from the diffs after it, frozen by hash) before C4.

## K7 results (2026-11-21)

`campaign.yml` at `0025e9d` (the merge of #173) [F]:

| Row | Result |
| - | - |
| K7a | `test_seal.py`, 10 tests, pass in CI on Linux, macOS and Windows (#173); holds |
| K7b | `WRONG-SHA256`: the plan job stops at the unseal step (`unseal: hash mismatch: the archive is not the committed one; no case runs`); both case jobs skipped; holds |
| K7c | `TEST-SHA256`: each job prints `sealed archive: hash matches, 2 cases`; T1 as the baseline (M6 pass), T2 M1, M2, M4 finding, M3 pass, M6 error; no disagreement; the artifacts hold only `T1.json`, `T2.json` and the report; holds |
| K7d | the marker appears 0 times in both runs' logs; in the artifacts once, in `T2.json`: M1's evidence quotes the compiler's error, the bad line included. The second clause applies |

So the logs are clean, but a held-out case that does not build would put
its patch text in a downloadable artifact before the results record.
M2's and M4's tails happened to show only build progress lines here; a
different patch could make them quote source too [I].

**Change and row before C4 [P].** `run_case.py` quotes no log lines for
held-out cases: evidence keeps its first line (`host-tests build exit 1`,
`qemu-psci build failed`, an exit code) and drops the `tail()` lines;
written and random cases unchanged.

| Row | Check | Expected |
| - | - | - |
| K7e | the change's unit test, then K7c again (`TEST-SHA256`) | the unit test: a held-out case's evidence has no log line; K7c: the same verdicts, the marker 0 times in the logs **and** the artifacts |

## K7e result (2026-11-21)

The change merged as #175; K7c again at `f0a5973` [F]: T1 and T2 with
the same verdicts as before, no disagreement; T2's M1 evidence is now
`host-tests build exit 1` alone; the marker appears 0 times in the log
and 0 times in the artifacts (`T1.json`, `T2.json`, the report). K7e
holds.

**K7 holds, so step C1 is complete.** The sealed channel is ready for
the owner's cases (section "For the owner" above). Until the owner's
hash is committed as `c3/HELDOUT-SHA256`, no sealed run with
`sealed_source=secret` can start.

## Historical faults: extraction (row H1, 2026-11-22)

`tools/campaign/history.py . OUT f1da2b1` on the Mac (git only, no
build), HEAD `0fc2296`; `history.json` here [F].

**Correction to the rule's counts above:** 13 commits match rule 1, not
14 (`798f152` starts with `feat:`; it was counted from a search for
"fix" anywhere in the subject); rule 2 leaves out 2, so 11 are eligible,
not 12. The rule itself is unchanged.

| Commit | Lines | Outcome | Case | Class | What the revert puts back |
| - | - | - | - | - | - |
| `a4c2dc1` | 45 | code moved | - | - | enforce irq ownership boundaries |
| `cfdf566` | 69 | code moved | - | - | harden stage2 boundary and mapping state checks |
| `604c17f` | 64 | code moved | - | - | address PR review feedback across scripts and isolation paths |
| `4f0d9ea` | 137 | rewrite (left out) | - | - | harden SMMUv3 command queue with circular depth tracking |
| `8b02d33` | 88 | code moved | - | - | portable stage-2 permission bits; fix execute-never encoding (MM1, MM2 |
| `7ec513e` | 638 | rewrite (left out) | - | - | SMMU command queue, hardware stream IDs and per-stream DMA tables |
| `de6291c` | 7 | kept | H1 | GIC-GROUP | GICD_CTLR written with the Secure layout's bits (G1NS, G0) |
| `3fbafae` | 13 | code moved | - | - | disable an SPI that cannot be delivered instead of letting it fire aga |
| `2b6f5ea` | 5 | kept | H2 | SMMU-TAG | the VMID left in a stream table entry's stage-2 table address |
| `4ccee17` | 41 | kept | H3 | GIC-ENABLE | virtual interface: list registers neither bounded by ICH_VTR_EL2 nor cleared per CPU |
| `be4eb32` | 10 | kept | H4 | CPU-ASSIGN | CPU_ON issued for a CPU the CPU map lacks |
| `93cf892` | 30 | kept | H5 | GIC-PPI | redistributor frames by fixed stride instead of GICR_TYPER affinity |
| `7dcbad5` | 2 | kept | H6 | CONTROL | a redundant zero initializer of a static array (no change in behaviour) |

6 kept, 5 "code moved" (the code they fixed has since been rewritten,
mostly the May 2026 fixes), 2 rewrites left out. H1 holds with the
corrected count. Classes named from the reverse diffs before the run;
H6 is a historical control (the fix removed a redundant initializer, so
its revert changes nothing). Patches: `tools/campaign/cases/hist/`;
cases file: `tools/campaign/cases/historical.json` (source
`historical`, new in `score.py` and `run_case.py`).

Six cases are too few for a rate; they are reported as cases, beside the
written and random sets.

## Historical faults: the run (rows H2, H3, 2026-11-22)

`campaign.yml` on `historical.json`, three shards, at `e9e2014` [F]:

| Case | Class | M1 | M2 | M3 | M4 | M6 | Cause, when every method passes [I] |
| - | - | - | - | - | - | - | - |
| H1 | GIC-GROUP | pass | build fails | pass | build fails | error | does not build: the GICD_CTLR macros it uses were renamed since; counted apart |
| H2 | SMMU-TAG | pass | pass | pass | pass | pass | not exercised: the revert lets VMID bits 3:0 into S2TTB bits 51:48, and the one DMA stream's VMID is 0xC0, whose low four bits are zero; read-back compares bits 51:4, so a second stream (VMID 0xC1) would show [I] |
| H3 | GIC-ENABLE | pass | pass | pass | pass | pass | equivalent under QEMU: the list registers are not cleared, but QEMU resets them to 0; on hardware they are UNKNOWN at reset |
| H4 | CPU-ASSIGN | pass | pass | pass | pass | pass | not exercised: CPU 2 is in QEMU's CPU map, so the missing check never matters |
| H5 | GIC-PPI | pass | pass | pass | pass | pass | equivalent under QEMU: QEMU's redistributor frames sit at the fixed stride the revert assumes and the boot CPU is core 0; the fix was for the board |
| H6 | CONTROL | pass | pass | pass | pass | pass | control: no finding from any method, as it should |

No disagreement (no expectations); H2 and H3 hold: every miss has a
named cause. **Every historical fault that builds is one QEMU or the
grant cannot show**: they were found and fixed because of the board's
documents (frames, list registers) or a second stream, which is why
they were bugs worth fixing and why a QEMU campaign misses them. Two of
them (H3, H5) are board questions for G3; H2 is a case for scenario 2
or a two-stream grant.

## Held-out cases written by a blind agent (design, 2026-11-29)

**Status:** design and expectations, 2026-11-29, written before any case is
sealed or run. The owner delegated the held-out cases ("please help me
write these held-out cases for the evaluation campaign by your way",
2026-11-29), after choosing historical faults in their place on
2026-11-22. Labels as above.

**What this can and cannot give [I].** The design's held-out slot exists
because read-back's author cannot tune for faults it never saw. Cases
written by Claude cannot be owner-independent: the same model wrote
read-back. What a separate writer can give is faults chosen without
looking at read-back's code, its tests or any earlier case, and fixed
before they are run. This section calls them **blind cases**, reports them
apart from the written, random and historical cases, and does not count
them as the owner's held-out set, which stays open.

**Design [P].**

1. **Writer.** A read-only agent with no conversation history, given only
   `src/`, `arch/`, `drivers/`, `include/`, `boot/`, the build files and
   `tools/campaign/taxonomy.json`. It is told not to open `tools/readback/`,
   `tools/el3-readback/`, the rest of `tools/campaign/`, `docs/`,
   `.github/`, `scripts/qemu/` or `tests/`, and to write nothing. It is told
   what each method looks at (one sentence each), not how. It returns ten
   cases: class, file, why the mistake is realistic, the edit as an exact
   text replacement, and an expectation per method, written before any run.
2. **Patches.** The main conversation turns each edit into `H<n>.patch`
   against `main` mechanically (an export, the replacement, `git diff`) and
   writes `H<n>.json` with the class and the expectation, in the
   workspace's `.work/` (never in the repository). An edit whose text does
   not match the file is recorded as such and not repaired by hand.
3. **Seal.** `seal.py DIR --build-check --source "campaign step C3, blind
   cases written by a read-only agent (2026-11-29)"`: the count, the
   classes, `builds` per case and the hash. A case that does not build is
   kept and counted apart, as the historical H1 was.
4. **Freeze.** The hash and count are committed as `c3/BLIND-SHA256`
   before the run. The owner sets the repository secret from the `.b64`
   file (step 3 of this record's design: Claude never sets the secret).
   From that commit until the run's artifacts are read, nothing under
   `tools/readback/`, `tools/campaign/` or HAVEN's sources changes; the run
   is on the commit that holds the hash.
5. **Run and score.** `campaign.yml` with `sealed=.../c3/BLIND-SHA256`
   (scenario 1, M1 to M4, M6 and M7); `score.py` against the agent's
   expectations; patches, the agent's reasons and every disagreement go
   into the results below, the patches' text only after scoring.

**Threats [I].** The writer is the same model family as read-back's
author and read HAVEN's code; the main conversation sees the patches when
it writes them (step 2), so its knowledge of them is not blind, which is
why step 4 freezes the tools first. Ten cases give wide intervals (with 10
of 10 detected, the lower 95 % bound is 69 %).

**`seal.py --source`.** One option added with this design: `--source TEXT`
names who wrote the cases in `cases.json` (default unchanged), with a unit
test, so the archive does not call these cases the owner's.

| Row | Check | Expected |
| - | - | - |
| B1 | the agent's answer | ten cases over at least four enforcement points, each with a class from `taxonomy.json` and an expectation for M1 to M4, M6 and M7; at least two expected to be missed by M6 |
| B2 | step 2 | every edit applies as written; any that does not is listed, not fixed |
| B3 | `seal.py --build-check` | at least eight of ten build |
| B4 | the history of `main` between the hash commit and the run | no change under `tools/readback/`, `tools/campaign/` or HAVEN's sources |
| B5 | the run | every case gives a verdict from every method it applies to; no method errors on a case that builds |
| B6 | the scored results | every disagreement with the agent's expectations and every miss of M6 has a named cause, recorded before anything changes |

## Blind cases: written and sealed (rows B1 to B3, 2026-11-29)

| Row | Result |
| - | - |
| B1 | the agent returned ten cases (H1 to H10) over the taxonomy's four enforcement points: stage 2 (S2-TYPE, S2-EXTRA, S2-MISSING), SMMU (SMMU-TAG, SMMU-EXTENT), GIC (GIC-ENABLE, GIC-PRIO), CPU and EL2 (EL2-TIMER, EL2-MAP, CPU-ASSIGN); it expects M6 to miss two (an EL2-TIMER and a CPU-ASSIGN case), and it named its least certain predictions. **Holds** |
| B2 | every edit's old text occurs once in its file at `14c27ff`; ten patches written by `make_patches.py` (difflib, kept with the archive in the workspace's `.work/`). **Holds** |
| B3 | `seal.py --build-check`: ten of ten compile (host tests, qemu-direct, qemu-psci); compiling, not passing: three then fail the host tests. **Holds** |

The agent was started a few minutes before this record's design merged
(#238); its instructions are the design's step 1, word for word in
substance, and nothing it saw changed in between (#238 touched only this
record, `seal.py` and its test). The archive's SHA-256 and count are in
`BLIND-SHA256`. From this commit until the run's artifacts are read,
nothing under `tools/readback/`, `tools/campaign/` or HAVEN's sources
changes (row B4).

## Blind cases: the run and the scores (rows B4 to B6, 2026-11-29)

Campaign run 46261955134 at `55e59ae` (the hash commit), scenario 1, five
shards; the plan job's unseal step checked the archive against
`BLIND-SHA256` before any case. Verdicts from the case files (the run's
artifacts); the patches and the agent's reasons are now in `blind/`.
**[F]** fact from the case files, the code or the history; **[I]**
inference.

| Case | Class | M1 | M2 | M3 | M4 | M6 | M7 | Agent expected (M1, M6) |
| - | - | - | - | - | - | - | - | - |
| H1 | S2-TYPE | **F** | pass | pass | pass | F | F | pass, F |
| H2 | S2-EXTRA | pass | pass | pass | pass | F | F | pass, F |
| H3 | S2-MISSING | **F** | pass | pass | pass | F | F | pass, F |
| H4 | SMMU-TAG | pass | pass | pass | pass | **pass** | **pass** | pass, F |
| H5 | SMMU-EXTENT | **F** | pass | pass | pass | F | F | pass, F |
| H6 | GIC-ENABLE | pass | pass | pass | pass | F | F | pass, F |
| H7 | GIC-PRIO | pass | pass | pass | pass | F | F | pass, F |
| H8 | EL2-TIMER | pass | pass | pass | pass | pass | pass | pass, pass |
| H9 | EL2-MAP | pass | pass | pass | pass | F | F | pass, F |
| H10 | CPU-ASSIGN | pass | pass | pass | pass | pass | pass | pass, pass |

F is a finding; bold marks a disagreement with the agent's expectation.
`score.py` lists five (H1, H3 and H5 on M1; H4 on M6 and M7) and the
summary job exits non-zero on disagreements, by design [F].

- **B4 holds**: `main` has no commit after `55e59ae` at the time the
  artifacts were read, and `blind.tar.gz` still hashes to the committed
  value [F].
- **B5 holds**: every case gives a verdict from every method that applies
  (M5 n/a in scenario 1); no method errors [F].
- Read-back (M6 and M7, which give the same verdict on every case) finds
  **7 of 10** (Clopper-Pearson 95 %: 35 % to 93 %): H1, H2, H3, H5, H6,
  H7, H9. Read-back alone finds 4 (H2, H6, H7, H9); the
  host tests find 3 (H1, H3, H5, all also found by read-back); the boot
  checks (M2, M4) find none [F]. On H6 the evidence differs: M6 names
  enable drift on CPUs 0 to 3 and priority drift of PPI 25 on CPUs 1 and
  3, M7 enable drift on CPUs 0 and 2 only [F]; what the EL3 dump covers is
  the likely reason [I], not checked here.
- Every case file says `"source": "heldout"`, because `seal.py` sets it;
  `score.py` groups by source, so these files must not be pooled with the
  owner's held-out cases later [F]. H10's class (CPU-ASSIGN, the agent's
  choice) fits a dropped trap bit loosely; the per-class tally counts it
  there.

**B6, the named causes.**

- **H1, H3, H5 on M1 (the agent expected a pass).** The host tests of
  the partition layout (`test_partition_layout`, and for H1 the cix
  layouts too) check the arguments `partitions_launch()` passes for A's
  regions, their attributes and the DMA size: configuration, not enforced
  state [F]. The agent was told not to open `tests/` (an instruction, not
  enforced), and it named M1 on H1 and H3 among its least certain
  predictions. H1's read-back evidence also names "partition memory
  mapped at EL2": read-back flags an EL2 leaf that overlaps a stage-2
  Normal region, and HAVEN's EL2 Device range from 0 to 0x40000000
  (`src/platform/qemu-virt/platform.c`) covers the UART page, now Normal
  at stage 2 [F].
- **H4 on M6 and M7 (expected: a finding).** Read-back does not compare
  an STE's S2VMID with anything: the grant carries no VMID for a stream,
  and the code compares no S2VMID field [F]. This is the blind spot the
  campaign's results list ("Outside what read-back reads: the DMA VMID
  (W21)") and v3's S9 had shown; a blind writer hit it independently.
  (Historical H2 is a different fault.)
- **H8 (expected miss, missed).** Read-back reads no CNTHP_CVAL_EL2 and
  the grant holds no budget [F], so it misses H8 whether or not a throttle
  happened before the snapshot; the case files do not show whether one
  did.
- **H10 (expected miss, missed): a new blind spot.** M6 reads each CPU's
  HCR_EL2 but checks only its VM bit (v15); M7 checks no HCR_EL2 bit (the
  EL3 dump's HCR_EL2 is printed, not compared) [F]. HCR_EL2.TSC, which
  routes a partition's SMC to HAVEN's PSCI mediation, is not checked, so
  a partition could reach the firmware's CPU_ON directly and no method
  sees it in scenario 1, whose guests make no SMC calls [I]. No earlier
  case had touched the trap bits.

**Reading [I].** On faults chosen without looking at read-back, it finds
the faults that change a field it compares, misses fields it reads but
does not compare (an STE's S2VMID, HCR_EL2 bits other than VM) and values
it does not read (CNTHP_CVAL_EL2), and four of its seven are found by no
other method. With ten cases the per-class rates mean little; the case
list does. Two follow-ups for the owner [P]: read-back v20 checks
HCR_EL2's trap bits (TSC, and the others HAVEN sets) against HAVEN's
expected value per partition, which is configuration, not grant; and the
STE's S2VMID against the VMID HAVEN allocates, if the grant names it.
These cases stay apart from the written, random and historical ones; the
owner's held-out set is still open.

## Independent review (2026-11-29)

A read-only agent that had not seen the work checked the two sections
above against the case files, the patches and the code. Every verdict,
count and disagreement matched. It found one factual error, now fixed:
the record named historical H2 as an earlier case of the S2VMID blind
spot; W21 and v3's S9 are. Its other points, all applied above:

1. M6 and M7 agree per verdict, not per evidence (H6).
2. M7 checks no HCR_EL2 bit; M6 checks only VM.
3. The first reading defined its own category ("seven of seven"); it now
   names fields compared, fields read but not compared, and values not
   read, with the interval for 7 of 10.
4. The taxonomy gives four enforcement points, not five.
5. "The agent could not see `tests/`" was an instruction, not a fact; the
   agent itself was unsure of M1 on H1 and H3.
6. H1's EL2 finding comes from HAVEN's EL2 Device range, not a UART
   mapping of its own.
7. H8 may not have been exercised; read-back misses it either way.
8. Smaller: #238 also changed `seal.py`'s test; B3 means compile; the case
   files' `heldout` source; H10's class.
