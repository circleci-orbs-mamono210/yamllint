# Integration coverage and release evidence

The public API and migration guide are in [README.md](../README.md); complete
usage examples are under [src/examples](../src/examples/). The sections below
identify each source run, its revision and the checks performed.

## v2.3.0 environment selection

Phase 4 (#5561) verified the implementation at
`0ee4d03a52cb9cc634e6aa5669345edb16c7bf21`. Main pipeline 201 passed all
31 jobs. The downstream pack had 25 successful direct prerequisites
(11 original jobs, four compatibility pairs, four output-file pairs and six
additional route jobs). The setup checks passed 109/109, the four fixed
compatibility pairs passed 762/762 test methods in total, and the six route
jobs passed 137/137, including 55 fault-control methods from #5568.
[CircleCI 201](https://app.circleci.com/pipelines/gh/circleci-orbs-mamono210/yamllint/201)

| Source job | What ran | Assigned methods passed |
| --- | --- | ---: |
| [E01 R2 · 3164](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/3164) | `cimg/python:3.14`, UID 1001, new venv | 25/25 |
| [E02 R2 · 3149](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/3149) | `cimg/python:3.13`, UID 1001, new venv | 30/30 |
| [E03 R2 · 3146](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/3146) | Ubuntu 22.04 after stage B, new venv | 25/25 |
| [E04 R2 · 3159](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/3159) | Ubuntu 24.04 after stage B, new venv; managed-base refusal checked at stage A | 23/23 |
| [E03 R1 · 3154](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/3154) | Ubuntu 22.04 after stage A, base `/usr/bin/python3` | 17/17 |
| [E01 execute-only · 3156](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/3156) | Prepared venv and caller's PATH in the default executor | 17/17 |

Real source-Orb steps in the four R2 jobs recorded A (1.38.0) after install,
B (1.37.1) when execute selected B, and the PATH launcher when selection
was omitted. The child-process and fault tests saw the Orb refuse a missing
explicit venv with status 2, empty stdout, its diagnostic on stderr and zero
yamllint launches. These observations satisfied verification plan §4.3 and
all 11 conditional design rows (14 distinct decisions) were accounted for.
The resulting **planned** registry scope is K0–K5, 11 jobs (eight successes
and three intentional failures). A human records the failing step and exit
status for K0, K2 and K4 in the CircleCI UI. K7 is omitted. #5574 repeats
the assigned pre-publication checks on the final RC.

### Candidate examples (#5575)

All nine source examples were packed with CircleCI CLI 1.11.0. Each packed
example matched its source and used the exact `orbss/yamllint@2.3.0`
reference. Strict YAML lint passed with yamllint 1.37.1 and 1.38.0.
The commands and executor matched the packed Orb from CI 201.

Each configuration passed the CircleCI YAML Language Server's schema
with its versioned import and again with the packed candidate supplied
inline. A local check expanded the executor and each command, then checked
the script bodies, typed parameters and step order with the repository's
`check-ci-contract.py`. The same local expansion reproduced CI 201's
complete CircleCI-compiled parameter probe, including its executor and all
30 steps from 19 input calls. [Validation schema](https://github.com/CircleCI-Public/circleci-yaml-language-server/blob/c3cc318c7597e070f1affa2602eb715aebe1fe9c/schema.json)

| Example | Candidate inputs checked | Execution evidence |
| --- | --- | --- |
| `example.yml` | Default executor, unpinned install, execute on PATH | Local lint exited 0 with 1.38.0 from the available wheels. |
| `base_python.yml` | Ubuntu 22.04, stage A, 1.38.0, `/usr/bin/python3` on install and execute | The candidate configuration expanded as specified. The E03 R1 execution record is CI 201 job 3154 above. |
| `virtualenv.yml` | Ubuntu 24.04, stage B, install with base and venv, execute with venv only, save `/tmp/yamllint-results/lint.txt` | Local lint exited 0 with 1.38.0. The file existed at the artifact path and its bytes matched stdout. |
| `execute_only.yml` | Two caller-prepared venvs, no Orb install, first call with `venv_path`, second with both paths omitted | First display reported 1.38.0, second reported 1.37.1. Both local lint calls exited 0. |
| `config_data.yml` | Multiline rules and the upstream name `relaxed` in two calls | Both local calls exited 0 with 1.37.1. |
| `list_files.yml` | Typed `list_files: true` with a YAML selection rule | The local listing included the fixture and exited 0 with 1.37.1. |
| `no_warnings.yml` | `no_warnings: true`, `strict: false`, parsable output, warning-only fixture | Local lint exited 0 with 1.37.1. |
| `output_file.yml` | Parsable output to a fresh file outside the target directory | Local lint exited 0 with 1.38.0 and the saved bytes matched stdout. |
| `target_paths.yml` | The two literal targets `-example.yml` and `./-` | Local lint exited 0 with 1.37.1. |

The README's two complete configurations and all 21 fragments (three
executors and 18 step lists) passed the same schema and expansion checks.
Fragments were checked inside a minimal job. The README's venv-and-save
example also ran locally with 1.38.0, exited 0 and saved stdout unchanged.

The local shell runs used separate Bash processes, a small checkout
fixture, an already-prepared Ubuntu 24.04 filesystem and a local wheel
directory with networking disabled. The checks inspected artifact paths
on disk. CircleCI API validation, hosted compilation and a new workflow
run for these examples are outstanding. CI 201 supplies the earlier real
Orb steps (L2) and observations across steps (L3). Phase 6 covers the
independent published consumer (L5).

## Phase 1 and 2 output-file checks for v2.2.0

This section records the verification of `execute.output_file` from #5508,
#5509 (Phase 1, parent #5506) and #5510 (Phase 2), and the split between
pre-publication and post-publication checks. Counts in the older sections
below belong to their own revisions.

### Recorded source CI

- Phase 1 source: [8fc9dcc](https://github.com/circleci-orbs-mamono210/yamllint/commit/8fc9dcc3a410ef77e08bde65178d9f0cd2d651b5).
  The three Phase 1 suites were verified locally for that revision and
  recorded in #5506; they were not yet part of the fixed-matrix CI.
- Phase 2 source: [239092a](https://github.com/circleci-orbs-mamono210/yamllint/commit/239092af05f6879212162c3b19a9752b01bb540d).
  All 24 reported CircleCI commit checks succeeded for this revision. The
  results below are the ones recorded in #5510 after its review of the code
  and the CircleCI artifacts.
- [Continue 1863](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1863)
  retained `phase5-config/contract-result.json` and
  `contract-negative-controls.log`: the source/packed/expanded comparisons
  passed and all 55 configuration fault-control test methods passed.
- [Downstream pack 1908](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1908)
  succeeded. This is source verification, not a production-publish result.

| yamllint | Configured image | Child-process, boolean and observer-control suites | Real `output_file` steps |
| --- | --- | --- | --- |
| 1.37.1 | cimg/python:3.13 | [1876](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1876) | [1879](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1879) |
| 1.37.1 | cimg/python:3.14 | [1877](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1877) | [1865](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1865) |
| 1.38.0 | cimg/python:3.13 | [1878](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1878) | [1872](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1872) |
| 1.38.0 | cimg/python:3.14 | [1870](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1870) | [1873](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1873) |

No output-file check is limited to a representative environment. Special
files, write failures through `RLIMIT_FSIZE`, log failures through
`/dev/full` and a closed pipe, directory permission bits and pseudo-terminal
cases run in all four pairs. Pairs or environments not listed here are not
covered. Local runs of the same suites are supplementary only.

### Child-process suites (#5508, #5509, #5506)

Every case runs the real `src/scripts/execute.sh` as a child process from a
temporary directory outside the repository. The parent checks the Orb's final
exit status, stdout, stderr, created entries and body calls, and reports
success only afterwards. Non-zero statuses are never converted to success
before the Orb. Cases with real yamllint are separate from cases that use a
controlled stand-in for fixed bytes, statuses, streaming or races.

| Suite (owner) | Methods | Scope |
| --- | --- | --- |
| `test-output-file.py` (#5508) | 20 | Public parameter and wiring; saving disabled keeps the stdout connection, statuses and files, and needs no `python3`; real-yamllint cases with saved bytes equal to stdout; stand-in bytes (CR, NUL, invalid UTF-8, colors, no final newline, more than 64 KiB) and statuses; literal path; yamllint's stdout is a pipe only when saving; `auto` format follows that connection; output is forwarded before the body exits; a non-blocking step stdout is waited for; body status combined with save/log outcomes; preparation failures; body start failure is not a result; entries created during the run are kept; write failure leaves no partial result; directory permissions |
| `test-output-destination.py` (#5509) | 13 | Newline/CR; existing regular file, directory, symlink, broken symlink and special file; missing or invalid parent; same path as a target file or `config_file`; inside a target directory, including a target that is itself a symlink and alternative spellings; upstream exclusions do not relax the rule; a symlink inside a target directory; `.` target with an outside destination; file targets with a destination in the working directory; existing input refusals precede `output_file` checks |
| `test-output-phase1.py` (#5506) | 8 | One method per row of the roadmap's exit-status table (seven rows) with real yamllint, plus a check that the result file and temporary data do not change target selection or lint results |

Fault detection is part of the same suites: `test-output-file.py` runs its
checks against broken copies of the script (for example a missing file,
missing or changed bytes, stderr mixed in, a wrong exit status, an ignored
save failure, a replaced existing file, a body that is not run, output held
until the end) and requires each to be rejected; `test-output-destination.py`
does the same for broken refusals.

Since #5510, `run-compatibility.py` runs these three suites and
`test-output-runtime.py` (23 methods) in every compatibility job, after the
five earlier suites. Each job therefore runs 113 test methods, or 127 on
1.38.0/Python 3.14, where the 14 target-boundary methods are added. The
boolean observer has recorded eight public parameter variables, including
`PARAM_OUTPUT_FILE`, since #5506.

### Real `yamllint/execute` steps with `output_file` (#5510)

Each `output-file-<yamllint>-py<python>` job installs the fixed yamllint
version and runs ten typed `yamllint/execute` steps from the packed source
Orb. `verify-output-file.py` observes them without adding a pipe or
pseudo-terminal: a `BASH_ENV` hook records each step shell's own
stdout/stderr, and a recorder at the body position records argv, raw
`PARAM_*` values and its own stdout/stderr, runs the real yamllint with the
inherited connections and returns its real exit status. The existing
`verify-boolean-parameters.py` is not used as evidence here.

| Case | Saving | Purpose |
| --- | --- | --- |
| `saving-omitted`, `saving-empty` | Disabled | yamllint keeps the step's stdout; no entry is created |
| `absolute-parsable` | Absolute path | One warning line saved |
| `relative-strict-clean` | Relative path | `strict` with clean input; 0-byte file |
| `hidden-warning` | Absolute path | `no_warnings`; 0-byte file |
| `config-file` | Relative path | `config_file` together with saving |
| `list-files` | Absolute path | `list_files`; the listing is saved |
| `auto-format` | Relative path | Empty `format`; standard format on a non-terminal stdout |
| `colored-format` | Absolute path | Color control characters are kept |
| `long-literal-path` | Relative path | Several targets, hyphen-leading and non-ASCII names, more than 64 KiB; destination name with spaces, quotes, `~`, `$HOME` and glob characters used literally |

For every case the final step requires: the body exited `0`; argv and raw
parameters match the typed values; yamllint's stderr is the step's stderr;
with saving, yamllint's stdout is a non-terminal connection different from
the step's stdout and exactly one new regular file exists; the saved bytes
equal a separate reference run of the same yamllint with a pipe as stdout;
no temporary file remains. `test-output-runtime.py` requires broken scripts
and corrupted observations to be rejected.

In the recorded jobs, the step's stdout was a terminal; with saving enabled,
yamllint's stdout was a non-terminal pipe; with saving disabled, it was the
step's connection. This describes those jobs only. Artifacts:
`output-file-runtime/results.json`, `state.json`, `runtime.json`, and the
saved and reference outputs.

Limits of this observation: it covers the success path only. The bytes that
reached the CircleCI log were not captured, because that would need the API
or an added pipe. Equality of the Orb's stdout and the saved file, streaming,
the Orb's non-zero paths and the save/forwarding failures are established by
the child-process suites above, not by these steps.

### Publication gate and configuration checks (#5510)

Downstream pack requires the eleven original jobs, the four-job
`compatibility-matrix` alias and the four-job `output-file-matrix` alias:
nineteen success dependencies in the expanded configuration. Production
publish requires that pack and alone receives `CIRCLECI_ORBS`; the tag and
branch filters are unchanged. `check-ci-contract.py` additionally checks the
`output_file` type, default and mapping in source, packed Orb and expanded
configuration; three compile-only probes covering two non-default
`output_file` values and one explicitly empty value; the complete suite list
of the compatibility jobs; the ordered steps
of the output-file jobs; and the pinned SHA-256 of every feature-owned suite
and observer. The eleven legacy job hashes and the boolean job hash are
unchanged.

### Pre-publication versus post-publication scope for v2.2.0

The roadmap (`220_ロードマップ` version 2, Phase 2) owns this split. The
right-hand column is planned work for #5514 and is not a result.

| Check | Before publication | After publication (#5514) |
| --- | --- | --- |
| Body exits `0`: saving disabled/enabled, parameter delivery, stdout equal to the saved file | Real `yamllint/execute` steps with the observer, and child-process suites | Direct execution of the registry Orb in success-required jobs |
| Body exits non-zero (`1`, `2`, including a silent strict warning): saving and the Orb's exit status | Child process of the real script with real yamllint; the parent checks status, stdout, stderr and file | D08: one intentionally failing job with a lint error and exit status `1`. Other non-zero paths are traced, not executed directly |
| Save failure, log-forwarding failure, and status priority when the body is also non-zero | Child-process suites with controlled real failures | D09 option (a): traced through pre-publication checks, embedding checks and published-artifact equality |
| Existing destination, conflicts with targets or `config_file`, other destination refusals; existing input refusals | Child-process suites: status `2`, Orb stderr, no body call, destination unchanged | D09 option (a): traced in the same way as the existing refusals |
| Script embedding and parameter delivery | Same revision's source, packed Orb and expanded configuration, including non-default `output_file` values | Full-content equality of the final RC's packed Orb and the published Orb (#5513) |
| Streaming of stdout while the body runs | Child-process suite with a controlled body; an implementation that holds output until the end is rejected | Traced through pre-publication checks, embedding checks and published-artifact equality |
| Artifact retrieval after a failed real step | Prepared and checked before the final RC by #5512; not a substitute for the published check | D08: the failed body step and its exit status `1`, the following file check, and the retrieved artifact |

The streaming check is evidence for the Orb's relay only. It makes no claim
about yamllint's own buffering or the display timing of the CircleCI UI.
The log-forwarding failure is verified with controlled failures; no method
to make a real CircleCI step log fail is known. D08's job stays failed in
CircleCI even when it meets its expectation; it is recorded separately and
is not part of the success-required source CI.

### Documentation prepared by #5511

README, all six examples and the CHANGELOG `Unreleased` entries describe the
adopted `output_file` contract for `orbss/yamllint@2.2.0`. Those references
are prepared release usage, not evidence of registry availability. Check the
type, default and description against `src/commands/execute.yml`, and the
saving, destination, format and exit-status statements against
`src/scripts/execute.sh` and the suites above. Statements about CI refer to
the recorded source CI in this section; none of them is a result of the
published Orb. Version heading, date and comparison links are finalized by
#5513. Examples are part of the packed Orb, so the documentation commit
needs its own `orb-tools/lint`, `orb-tools/review` and `orb-tools/pack`
results.

## v2.2.0 release candidate and published Orb comparison (#5513)

#5513 finalizes the CHANGELOG heading `2.2.0`, its date and the comparison
links, and the README release notes, in the release candidate. The procedure
is [RELEASE_V2_2_0.md](RELEASE_V2_2_0.md).

`.circleci/compare-orbs.py` compares, in full, the packed Orb that the
release candidate's CI verified, the packed Orb that the tag pipeline
generated and the published Orb, and writes the result as the release
record. Its fault controls, `test-compare-orbs.py` (11 methods), run in all
four compatibility jobs: reformatted copies match; changed scripts, examples,
parameters, whitespace and line endings do not; ambiguous YAML is not
compared; and the record fails without the pinned tool, a clean checkout of
the release candidate, the tag on that commit or a CHANGELOG date equal to
the publication day in JST. Both files are pinned in
`compatibility-contract.json`, so the release candidate fixes the tool's
version. The comparison result itself is recorded under #5513 after
publication; it is not a result of this source CI.

## v2.1.1 boolean runtime regression (#5504)

The historical evidence below is retained for its recorded revision. It does
not prove the v2.1.1 candidate or the published v2.1.0 boolean behavior.
[Pipeline 135 analysis](BOOLEAN_RUNTIME_FIX.md) explains the missing flag and
the distinction between observed CI evidence and the inferred encoding cause.

Every one of the four compatibility jobs now runs 49 test methods (63 on
1.38.0/Python 3.14, including the 14 target-boundary methods), then the original
omitted-parameter inline command, followed by ten actual inline Orb calls:
config-file, config-data, visible strict warning, hidden warning, hidden strict
warning, visible error, file listing, omitted booleans, explicit false booleans,
and literal targets. The public arguments are real YAML booleans; no step
converts the runtime `PARAM_*` environment to make the assertions pass.

`verify-boolean-parameters.py` records only the seven public parameter variables,
real upstream argv/status/stdout/stderr, package versions and allowlisted CI
identity. It returns success for expected upstream nonzero statuses only after
all assertions pass. A pending-case state machine rejects missing, duplicate
or reordered bodies. Version-display calls are separate from body calls.
`test-boolean-runtime.py` exercises both encodings, proves the old conditions
fail numeric cases, and rejects bad flags/status/output/body observations.

Artifacts: `compatibility/results.json` and suite logs, plus
`boolean-runtime/runtime.json`, `state.json`, `last-observation.json`, and
`results.json`. On failure the last observation is retained but is not PASS.
The `phase5-config` artifacts bind the source, pack, compiler output, all four
runtime sequences and success dependencies to downstream pack/publish.
All eleven legacy job hashes are unchanged. Updated feature hashes explicitly
bind the #5504 suites and observer; historical feature commit IDs are provenance,
not a claim that the modified tests are byte-identical to those old commits.

Local checks never establish cimg execution, CircleCI completion, publication
or registry-consumer acceptance. Use [RELEASE_V2_1_1.md](RELEASE_V2_1_1.md) and
record new results for the final RC, tag and dedicated consumer branch.

## Verified Phase 5 source baseline

Reviewed on 2026-10-29 for #5492 and the #5497 documentation handoff:

- Source: [9bdc52b627986e18a6da4ba02c8a621387f554e1](https://github.com/circleci-orbs-mamono210/yamllint/commit/9bdc52b627986e18a6da4ba02c8a621387f554e1).
- CircleCI pipeline identity: `fe2ed4d1-9df3-4e44-8273-a4f7c82d2f8a`.
- All 20 reported CircleCI commit checks succeeded, including the original
  eleven jobs, four compatibility jobs, continue and downstream pack.
- [Continue 1582](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1582)
  retained `phase5-config/`: source/packed/expanded comparisons passed and
  all 16 configuration fault-control test methods passed.
- [Downstream pack 1598](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1598)
  succeeded. This is source verification, not a production-publish result.

| Compatibility job | yamllint | Configured image | Actual Python | Test methods |
| --- | --- | --- | --- | --- |
| [1584](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1584) | 1.37.1 | cimg/python:3.13 | 3.13.18 | 43 |
| [1592](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1592) | 1.37.1 | cimg/python:3.14 | 3.14.10 | 43 |
| [1591](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1591) | 1.38.0 | cimg/python:3.13 | 3.13.18 | 43 |
| [1593](https://circleci.com/gh/circleci-orbs-mamono210/yamllint/1593) | 1.38.0 | cimg/python:3.14 | 3.14.10 | 57 |

All four recorded pathspec `1.1.1` and PyYAML `6.0.3`. The total is 186 test
methods plus their subtests. Each job also passed the actual inline default
execute step after its suites. The 57-method job includes the 14 Phase 1
methods; the other suites contribute 15 + 9 + 16 + 3 methods in each pair.
The original default-install jobs resolved yamllint `1.38.0`; the separate
`install-version-test` resolved the explicitly requested `1.37.1`.
These are observed versions, not permanent pins or promises about later runs.

The artifacts' revision/source hashes, runtime identity, suite logs and final
job statuses were checked together; metadata alone is not a passing result.
This recorded baseline predates the #5497 documentation/example edits.
It does not establish CI success for those edits, a release candidate, or
`orbss/yamllint@2.1.0` downloaded from the registry. Run the affected checks
for the documentation commit and all required checks for the final RC.

## Phase 5 integration and release gates (#5492)

The configuration adds four mandatory `compatibility-tests` instances while
keeping all eleven existing job bodies unchanged. The table describes the
configured coverage; only results from the applied revision's CircleCI run
establish CI success. Local runs and configuration expansion are supplementary.

| Job | Explicit install.version | Executor image | Role |
| --- | --- | --- | --- |
| `compatibility-1.37.1-py3.13` | 1.37.1 | cimg/python:3.13 | Older upstream: existing and added behavior |
| `compatibility-1.37.1-py3.14` | 1.37.1 | cimg/python:3.14 | Existing README fixed-version example on the default executor |
| `compatibility-1.38.0-py3.13` | 1.38.0 | cimg/python:3.13 | Compare upstream versions with Python held constant |
| `compatibility-1.38.0-py3.14` | 1.38.0 | cimg/python:3.14 | New upstream on the default executor |

Each job runs the real-upstream Phase 2/3/4 suites and the Phase 5 combinations,
then runs the actual inline `yamllint/execute` command with all parameters
omitted. `run-compatibility.py` checks the installed yamllint version, Python
minor version and checkout commit. Missing dependencies, failed suites or
incomplete/skipped test summaries fail the job.

### Assignment of all eleven verification scopes

`V+P` means both upstream and Python may affect behavior: all four pairs run
the case. `Neither` means source/argument structure independent of those
versions: one check on the exact revision is sufficient. Successful install
alone never substitutes for behavior verification.

| Scope | Dependency / allocation | Evidence and rationale |
| --- | --- | --- |
| Existing parameters and minimum configuration | V+P / four pairs; resource configuration once | Actual inline default execute; config/strict/format tests; existing eleven jobs below |
| Target/option boundary | V+P / four pairs; pure argv checks once | Real literal and multiple-target cases in list-files/combinations; Phase 1 recorder suite once |
| Standalone `-` refusal | Neither / once normal; four listing runs retained with Phase 4 | Phase 1 child-process refusal; Phase 4 listing refusal; exact code, Orb stderr and no body call |
| config_data effect and conflict | V+P / four pairs | Phase 2 real configuration controls and normal refusal; Phase 4 listing refusal and settings selection |
| no_warnings with strict/format | V+P / four pairs | Phase 3 statuses plus Phase 5 standard/parsable, strict on/off, hidden/visible warnings |
| list_files and configured selection | V+P / four pairs | Phase 4 discovery/file/data and simple exclusions |
| list_files with no_warnings | V+P / four pairs | Phase 5 both booleans, both strict values, standard/parsable, config file/data |
| New parameters omitted | V+P / four pairs | Actual default inline command and Phase 5 existing config_file/strict/format cases with all new variables absent |
| New and existing parameter combinations | V+P / four pairs | Phase 5 two literal targets, file/data, strict, format and warning display; Phase 4 list options |
| Version-specific file selection | V+P / four pairs | Phase 4 fixed expectations for each upstream version, separated from common patterns |
| Script embedding and parameter delivery | Neither / once before continue | Source/packed/official compiler output and compile-only parameter probes, including true/false and multiline data |

### Existing eleven purposes and fixed-version counterparts

| Existing job (unchanged body) | Fixed-version counterpart or independent configuration check |
| --- | --- |
| command-tests | Install followed by actual inline execute with all defaults, in every pair |
| resource-class-test | Existing medium allocation job retained once; expanded medium and default small declarations checked |
| custom-image-test | Both upstream versions on Python 3.13, with full behavior suites |
| install-command-test | Actual install command and resolved package version checked in every pair |
| install-version-test | Existing 1.37.1 install check retained; both fixed versions also have full behavior suites |
| negative-test | Phase 4 normal-lint invalid YAML control, separate from listing, in every pair |
| targets-test | Phase 4 literal/directory targets and Phase 5 multiple targets; Phase 1 shim unchanged |
| config-file-test | Phase 2 real default/config-file controls and Phase 5 file configuration |
| strict-test | Phase 3 strict warning status and Phase 5 visible/hidden warning combinations |
| format-test | Phase 3 parsable results and Phase 5 standard/parsable combinations |
| combined-parameters-test | Phase 5 two warning files with file/data, strict and parsable output; original selection controls and shim retained |

The pure Phase 1 suite runs in `compatibility-1.38.0-py3.14` only. The canonical
JSON hashes in `compatibility-contract.json` bind all eleven job bodies and
inherited suites to the reviewed file hashes (updated by #5504 as described above). Both #5491 CI shims and
their fault controls are unchanged. Their rerun is integrated regression,
not a new independent acceptance decision for the same negative cases.
`test-combinations.py` reuses the Phase 4 real-upstream recorder. The added
#5504 actual-command observer and its failure controls are described above.

### Checked continuation and publication boundary

After lint, setup pack, review and ShellCheck succeed, the continue job uses
`cimg/python:3.14`, checks its curl/jq/yq prerequisites, and installs the
checksum-pinned CircleCI CLI 1.11.0 for configuration processing.
`prepare-ci-contract.sh` extracts the setup pack's `orb.yml`, injects it into
the checked-out downstream source, and compiles the setup, downstream and
parameter-probe configurations with the official CLI.

`check-ci-contract.py` compares the actual source environment definitions,
packed scripts/API, expanded executable scripts, parameter values, fixed
versions/images, inherited jobs and success-only release dependencies.
`test-ci-contract.py` deliberately corrupts these observations to verify the
checker detects missing matrix jobs/dependencies, changed scripts/mappings,
failed-status acceptance, widened publish filters, misplaced Context and an
unverified continuation path. These controls do not simulate CI failure pipelines.

The verified `/tmp/yamllint-phase5/injected.yml` is passed directly to
orb-tools/continue. Its checkout, workspace attach and reinjection options
are disabled because the pre-steps already supplied the checked input.
The Orb remains inline source from the same revision, with no development
publish or registry fallback. Parameter probes are compiled only and never
continued; invalid probe inputs do not create intentionally failing CI jobs.

Downstream pack requires all eleven original jobs and the complete four-job
`compatibility-matrix` alias. Expanded config must name all fifteen success
dependencies. Since #5510 it also requires the four-job `output-file-matrix`
alias, nineteen success dependencies in total; see the v2.2.0 section above. Production publish requires that pack, keeps the existing
release-tag/branch filters, and alone receives `CIRCLECI_ORBS`.
No release tag or publication is performed by these checks.

### Evidence and completion procedure

| Location in CircleCI artifacts | Contents / interpretation |
| --- | --- |
| Continue job: `phase5-config/` | Exact packed/injected/expanded/setup/probe YAML, CLI version, dependency tools, identity, comparison report and fault-control log |
| Each compatibility job: `compatibility/` | Actual yamllint/Python/packages, configured image, checkout SHA, source hashes, CI job/workflow references and full suite logs |
| Each original job: `runtime/runtime.json` | Resolved versions/packages, image, case and CI references; default installs are distinct from install-version-test |

Image tags are the required `cimg/python:3.13` and `3.14`; record their actual
Python patch and dependencies at runtime, not an assumed patch version.
The configured image is not represented as an observed immutable digest.
Runtime metadata alone is not a test-success claim: inspect the matching
job's final status, including the inline execute step after the suites.
Only an allowlist of CI identifiers is recorded; credentials and complete
process environments are never exported. Workspaces are workflow-scoped:
the setup artifact and downstream artifacts are correlated by the checkout
SHA and pipeline/job links, not by assuming a shared workspace across continue.

For #5492 AC1/2/4/7/9, retain a successful CircleCI run of the applied revision
covering every listed case and artifact. For AC3/5/6, retain the matching
comparison and failure-control artifacts as well. Pass that same revision,
scope table and CI evidence to #5497 and #5493. A later source/config change
requires the affected checks to run again. This does not establish publication
or published-Orb acceptance.

For supplemental local runs, install each required yamllint version and run:

```bash
python .circleci/run-compatibility.py --version 1.37.1 --python-version 3.13 --local --evidence-dir /tmp/yamllint-local
```

`--local` explicitly records that the configured cimg image was not executed.
It does not satisfy CircleCI acceptance, even when the host Python matches.

## Phase 4 file-listing checks (#5496)

`execute.list_files` is a boolean with a `false` default. Only `true` adds
`--list-files` before the target boundary. The existing `Execute yamllint`
step writes the upstream listing directly to stdout; the separate version
step is unchanged. No artifact or structured report is created by the Orb.
The same target parsing and configuration selection apply in both modes.

Run the suite once with each of yamllint 1.37.1 and 1.38.0 installed:

```bash
python3 .circleci/test-list-files.py -v
```

The suite requires Python 3.8+, Bash, PyYAML and real yamllint in the running
Python environment. Missing dependencies or unsupported yamllint versions
fail the suite. It prints the Python, yamllint, PyYAML and pathspec versions;
dependency installation and the fixed CI environment belong to #5492.

| Acceptance criterion | Verification in `test-list-files.py` |
| --- | --- |
| AC1: configured selection and exclusion | Directory with `yaml-files` and simple `ignore`; compare stdout, stderr, status and exact argv against the same installed upstream |
| AC2: listing does not lint; false preserves lint | Instrument real `linter.run` to fail if called; listing succeeds, a normal-lint control triggers the guard; unset/false retain normal valid/invalid YAML results |
| AC3: common validation and settings | Discovery, file-only and data-only selection; child executions with standalone `-` or both settings require status 2, Orb stderr, empty stdout and zero body calls |
| AC4: strict and format | Both strict values and all five valid upstream formats preserve the listing; invalid format and invalid settings preserve the same installed upstream's rejection |
| AC5: upstream pattern semantics | Simple common cases are separate from the fixed per-version negative-pattern cases below; no Orb-side correction |
| AC6: no independent file checks | Source only adds a CLI option; the real-linter guard and nonexistent/invalid fixtures corroborate absence of an Orb existence, readability or YAML-validity gate |
| AC7: listing success is not lint success | Nonexistent path and invalid YAML each appear in a successful listing but fail normal lint in separate calls |

The pattern fixture contains `fixtures/keep.yml`, `drop.yml`, `skip.yml`,
`extra.yaml`, `note.txt` and `sub/keep.yml` (all under `fixtures/`).
The following are fixed expected memberships, not fixed output ordering:

| Configuration | yamllint 1.37.1 | yamllint 1.38.0 |
| --- | --- | --- |
| Common: `yaml-files: ['*.yml']`, `ignore: ['fixtures/skip.yml']` | keep.yml, drop.yml, sub/keep.yml | Same |
| Negative `yaml-files: ['*.yml', '!drop.yml']`, no ignore | keep.yml, skip.yml, sub/keep.yml | Same, asserted separately |
| `yaml-files: ['*.yml', '*.yaml']`, `ignore: ['!keep.yml', 'fixtures/']` | Empty | keep.yml, sub/keep.yml |
| `yaml-files: ['*.yml', '*.yaml']`, `ignore: ['*.yml', '!fixtures/']` | keep.yml, drop.yml, skip.yml, extra.yaml, sub/keep.yml | extra.yaml |

Each listing is also compared byte-for-byte with a direct invocation of the
same installed version on the same fixture. The suite records dependency
versions; the table does not promise identical behavior for arbitrary future
dependencies. The Orb neither sorts nor deduplicates the upstream output.
Explicit paths, option-like names, spaces, literal shell text, duplicate
targets, `./-` and empty-target fallback are checked against upstream too.

The recording shim logs each argument array and calls the real upstream CLI
in the child process, preserving its actual exit status and output without
converting failures to success. The parent asserts exactly one body call and
the full observed result. Both refusal tests invoke the actual source script
as a subprocess and require zero body calls; the separate version step is
not part of that count. Executed mutations independently break each refusal
condition and prove the guard rejects unexpected success, a wrong code,
missing/misdirected diagnostics and a body call. Additional executed mutants
prove detection of no invocation, a missing listing flag, wrong status,
extra stdout/stderr and a dropped target.

Listing success is not proof of existence, readability, YAML validity or lint
success. Upstream argument and configuration validation still runs, and its
errors are propagated. Valid `strict`, `format` and `no_warnings` do not
change listing results; the `no_warnings` integration is owned by #5492.
Manual runs of this suite are source/local checks. Phase 5 also runs it in
all four fixed CI pairs; the recorded baseline above identifies the integrated
revision and results. #5492 owns the matrix, mandatory CI wiring,
packed/expanded checks and release dependencies.
#5497 owns the full user documentation and #5493 owns publication.

## Phase 3 warning-display checks (#5495)

`execute.no_warnings` is a boolean with a `false` default. Only `true` adds
`--no-warnings` before the target boundary. It changes warning display, not
rule severity or exit-code handling. Warning-only input returns `0` without
strict mode and `2` with strict mode, even when warnings are hidden. Errors
remain visible and return `1` with either strict value.

Run the feature checks from the repository root:

```bash
python3 .circleci/test-no-warnings.py -v
```

The suite requires Python 3.8+, Bash, PyYAML and actual yamllint in the running
Python environment. Missing dependencies fail the suite. It prints the
installed yamllint and Python versions and does not install dependencies.

| Acceptance criterion | Verification in `test-no-warnings.py` |
| --- | --- |
| AC1: warning-only, no strict | Assert empty warning output and status `0` independently |
| AC2: warning-only, strict | Assert empty warning output and status `2` independently |
| AC3: error present | Use a fixture with both a warning and a trailing-spaces error; check error visibility, warning suppression and status `1` for both strict values |
| AC4: unset or false | Require unchanged argv, stdout, stderr and status against the same installed upstream without `--no-warnings`; compare unset and false results |

The verification shim calls real yamllint, captures its actual arguments,
status, stdout and stderr, and only returns success if all values exactly
match the expected observation. That expectation is first checked against
the required status and warning/error output conditions. A completion marker
and exactly-one-call check prevent an unexecuted command from passing.
Each acceptance case is also run through the upstream CLI entry point without
the verifier's success conversion, checking the Orb's real exit status.

Negative controls demonstrate detection of unexpected success, wrong status,
missing or extra output, changed arguments and no invocation. The suite also
checks source parameter wiring, `config_data`, and multiple selected targets.
Manual runs do not establish a CircleCI run or a published-Orb result.
Phase 5 executes this suite in all four CI pairs, as recorded above.
#5492 owns the fixed cimg/python compatibility matrix, CI integration,
`strict`/`format` and `list_files` integration, and publication dependencies.
#5497 owns the complete user documentation; #5493 owns publication.

## Phase 2 configuration-data checks (#5494)

`execute.config_data` is a string with an empty default. Empty values omit
`--config-data`; non-empty values are passed as one unchanged argument.
Both settings empty preserve discovery, and `config_file` alone preserves
file selection. Setting both to non-empty values returns status `2` with
`yamllint Orb: config_file and config_data cannot both be non-empty.` on
stderr, before the lint body is called. The version-display step is separate.

Run from the repository root in a Python environment with yamllint installed:

```bash
python3 .circleci/test-config-data.py -v
python3 .circleci/test-target-boundaries.py -v
```

The new suite requires Python 3.8+, Bash, PyYAML and actual yamllint in the
same Python environment. Missing yamllint fails the suite; dependencies are
not installed automatically. The Phase 1 suite additionally needs Bash 4+
for the existing CI shims, so macOS users should select that Bash on `PATH`.

| Acceptance criterion | Verification in `test-config-data.py` |
| --- | --- |
| AC1: one literal argument and effective configuration | Exact argv for multiline quoted YAML; real default-failure/config-success control |
| AC2: empty means omitted; non-empty is not normalized | Empty and unset cases; whitespace, newline, tab and other literal values |
| AC3: discovery and config-file behavior | Real local `.yamllint` discovery and explicit file overriding discovery |
| AC4: pre-execution conflict refusal | Child execution of the actual script; parent asserts status 2, Orb stderr and zero body calls |
| AC5: upstream owns interpretation and exit results | Same installed version invoked directly and through the script; compare status, stdout and stderr for malformed YAML, unknown rules, `relaxed`, whitespace and scalar inputs |
| AC6: refusal verifier detects faults | Execute five temporary mutants: success, wrong status, absent diagnostic, stdout-only diagnostic, and body invocation |
| AC7: no shell reevaluation | Exact argv and absence of side-effect files for shell metacharacters, including a real upstream case |

The suite also checks source parameter wiring and strict/parsable warning
behavior. Real-upstream output includes the installed version and Python
version. Assertions compare against the same installed upstream instead of
fixing its full diagnostics across versions. Invalid syntax and an unknown
rule must fail; arbitrary non-empty strings need only retain upstream behavior.

Configuration conflict validation is common input validation, before option
construction and the body call. #5496 owns list-files wiring and its refusal
checks. #5492 owns the mandatory CI integration, fixed release matrix,
packed-Orb/expanded-config comparisons, and publication dependencies.
Manual runs do not establish a CircleCI run, the cimg/python matrix,
or verification of a published Orb. Phase 5 executes this suite in all four
CI pairs, as recorded above. #5497 owns the complete user documentation.

## Phase 1 target-boundary checks (#5491)

The source change adds `--` between the Orb options and literal target paths.
The `targets-test` verifier now requires `--` as its first argument, then
checks the exact target count and values. The `combined-parameters-test`
verifier requires the boundary after the options and treats every remaining
argument as a target. Both forward the original arguments to real yamllint.
The existing invocation-count and completion-marker checks are retained.

Run the supplemental regression suite from the repository root:

```bash
python3 .circleci/test-target-boundaries.py -v
```

It requires Python 3.8 or newer, PyYAML, and Bash 4 or newer on `PATH`.
The existing CI shims use Bash `mapfile`; the macOS system Bash 3.2 is not
sufficient to replay those shims. The suite does not install dependencies.

The suite runs `src/scripts/execute.sh` in child processes and records exact
arguments using a controlled yamllint executable. It covers literal paths,
empty-line handling, the `.` fallback, option-like names, shell metacharacters,
exit-status propagation, and standalone `-` rejection. Rejection requires all
three conditions: status `2`, the Orb diagnostic on stderr, and no lint body
invocation. Fault-injected child scripts demonstrate that a wrong status,
missing diagnostic, or body invocation fails that assertion.

The suite also extracts and exercises the two verifier scripts and their
invocation guards directly from `.circleci/test-deploy.yml`. It checks valid
calls, missing or misplaced boundaries, missing or additional targets, changed
target values, and calls that never ran. It preserves the separate `--version`
path. These are local assertions using controlled executables; they do not
establish that CircleCI or real yamllint passed.

Actual yamllint probes separately record the version, Python version,
tested source, inputs, status and output. Phase 5 (#5492) integrates these
rejection checks into the mandatory CI and publication dependencies; Phase 4
(#5496) supplies list-files mode and its refusal checks. The integrated
results are recorded above. The historical v2.0.0 coverage record follows.

## Phase 6 documentation and Phase 7 handoff (#5497 / #5493)

Historical v2.1.0 handoff below: retain it as the earlier scope record.
Examples targeted v2.1.1 for #5504, which used RELEASE_V2_1_1.md; #5511
prepares them for v2.2.0. The later
published v2.1.0 consumer failure is documented in BOOLEAN_RUNTIME_FIX.md.

The README describes the adopted #5491 behavior changes; #5497 does not
redefine that adoption or the Phase 2/3/4 contracts. The examples preserve
the minimum workflow and add data/name configuration, warning suppression,
listing and literal paths including `./-`. Their `orbss/yamllint@2.1.0`
references are prepared release usage, not evidence of registry availability.

### Documentation verification

Check all public types/defaults against `src/commands/execute.yml`,
`src/commands/install.yml` and `src/executors/default.yml`. Cross-check the
four configuration-selection cases, warning/strict status table, listing's
non-guarantees, valid and invalid parameter handling, literal target migration
and overlapping status `2` explanations against the source and feature suites.
Do not infer a unique failure cause from the exit code alone.

Pack the source including **all** examples, extract each example's `usage`,
and substitute the packed Orb inline for local configuration processing.
Process each with the official CircleCI CLI and inspect parameter delivery.
That substitution verifies the source example, not resolution of the prepared
registry reference. Keep local replay, actual CircleCI success and published
consumer success as separate results. Documentation changes can affect the
packed Orb because it contains examples; use a newly packed artifact for the
final candidate even when scripts and command definitions are unchanged.

### Pre-publication versus published-consumer scope

| Check | Pre-publication source CI | Required published-consumer check in #5493 |
| --- | --- | --- |
| Standalone `-`; both settings non-empty | Both modes: child script, status `2`, Orb stderr, zero body calls | Direct refusal execution is outside the mandatory scope |
| Invalid `strict` reaching the script | Existing Phase 1 source refusal; public parameter remains boolean | Not a new required failing consumer job |
| Script embedding / parameter delivery | Same revision's packed Orb and expanded config | Trace through equality of the published Orb and verified packed Orb |
| Minimum workflow and `config_file` | Existing jobs plus fixed-version counterparts | Direct registry Orb execution |
| `config_data` effect | Default/configuration controls and combinations | Direct registry Orb execution with an effective setting |
| `no_warnings` and `strict` | Actual upstream status and output assertions | Direct registry Orb execution of representative combinations |
| Listing and accepted paths | Fixed-pair selection, literal and hyphen-leading targets | Direct registry Orb listing and accepted boundary cases |

Expected upstream nonzero results, including strict warnings, are verified
with real yamllint and a shim that checks the exact status and required output
before reporting test success. Do not unconditionally swallow failures.
The body-not-invoked guarantee excludes the separate version-display step.

The independent consumer configuration must reference the published
`orbss/yamllint@2.1.0` directly. It must not use setup/continue, inline
injection, source-Orb substitution, publish or the publishing Context. If a
dedicated verification branch is used, do not merge its consumer-only config
into main. Refusal evidence is traced from pre-publication CI through the
packed/expanded comparison and published-artifact equality; do not describe
it as direct published-Orb refusal execution.

### Release finalization owned by #5493

| Item | Prepared by #5497 | Finalize / verify for release |
| --- | --- | --- |
| README and every bundled example | Intended `orbss/yamllint@2.1.0`, with preparation wording | Full exact-version review; update preparation wording to reflect the actual release stage |
| CHANGELOG heading and date | Keep changes under `Unreleased`; no invented release date | Move the release entries to `2.1.0` with the actual release date |
| Comparison links | Keep `Unreleased` at `v2.0.0...HEAD` during development | `2.1.0`: `v2.0.0...v2.1.0`; `Unreleased`: `v2.1.0...HEAD` |
| Source verification | Historical Phase 5 baseline and scope above | Fix the RC including final documents, then pass all required checks on that revision |
| Publication and consumer results | No success claim | Record actual tag/commit, CI, publish time, packed equality and independent consumer results separately |

The adopted [orb-tools v12.5.0 RC011 implementation](https://github.com/CircleCI-Public/orb-tools-orb/blob/78fe512bb2b1355667ef0f53bb8e7518f519332c/src/scripts/review.bats)
compares only the major of each bundled example's Orb reference with the
release tag major. It neither reads README nor proves exact `2.1.0` equality.
It skips without a production tag; a branch skip is not a release success.
Perform the full-version review above separately and require non-skipped
RC011 success in the real release-tag pipeline. Local checks of its logic
do not establish that tag-time result.

## v2.0.0 integration test coverage

This matrix tracks #5487 against the #5486 baseline commit
`9829e024c0d643550f0c4fb234da43d98af2acf7`.
Tests run against the source Orb injected by the setup workflow.

### Existing cases and their assertions

| Job | Purpose and input | Expected result | Change in #5487 |
| --- | --- | --- | --- |
| `command-tests` | Default executor; install and execute with no parameters after checkout | Install succeeds; the repository passes its `.yamllint` configuration | Preserved |
| `resource-class-test` | `yamllint/default` with `resource_class: medium`; default install and execute | Job runs with the requested executor configuration and lint succeeds | Preserved |
| `custom-image-test` | `yamllint/default` with `image: cimg/python:3.13` | Install and execute succeed in that image | Preserved |
| `install-command-test` | `cimg/python:3.14`; default install | `yamllint --version` succeeds | Preserved |
| `install-version-test` | Install `version: "1.37.1"` | Python package metadata equals `1.37.1` | Preserved |
| `negative-test` | `/tmp/yamllint-negative/invalid.yml`, containing a tab indentation error | yamllint exits `1` | Tightened from any nonzero status to exactly `1`; path and invalid input preserved |
| `targets-test` | `targets-test/valid/`, one explicit file, and two newline-separated files; invalid YAML remains outside the selected directory | Exactly the requested arguments reach yamllint; all three invocations succeed | Existing directory and multiple-file calls preserved; single-file case, argument checks, and invocation count added |
| `config-file-test` | Existing long line in `config-file-test/test.yml`; `config-file-test/yamllint-ci.yml` disables the line-length rule | Default configuration exits `1`; Orb execution with `config_file` succeeds | Default failure tightened to exactly `1`; custom-config assertion preserved |
| `strict-test` | Existing `strict-test/test.yml` and `strict-test/yamllint.yml`, with line-length warnings | `strict: false` succeeds; `strict: true` passes `--strict` and produces exactly `2` | Preserved |
| `format-test` | Existing `format-test/test.yml` and `format-test/yamllint.yml`; `format: parsable` | `--format parsable` is present; exit `0`; output has `path:line:column: [warning]` format | Preserved |

The executor cases above exercise the configured executor through CircleCI;
they do not claim to introspect its allocated resources from inside the job.
No existing job or fixture path is renamed. The seven jobs marked
"Preserved" are unchanged from the baseline.

### Target selection cases

`targets-test` retains these fixtures:

- `targets-test/valid/first.yml`
- `targets-test/valid/second.yml`
- `targets-test/invalid/invalid.yml`

The verifier compares the actual argument array with
`targets-test/expected-targets.txt` before calling the real yamllint executable.
This detects a dropped second target even when both valid files would pass.
It checks these three invocations in order:

1. One directory: `targets-test/valid/`.
2. One file: `targets-test/valid/first.yml`.
3. Two files: `first.yml` and `second.yml` supplied on separate parameter lines.

`targets-test/verified-calls.txt` must contain three successful invocations.
`targets-test/bin/yamllint` is a verifier, not a replacement linter: it delegates
to the installed executable and propagates any failure.

### New combined case

New job: `combined-parameters-test`.

| Item | Input or assertion |
| --- | --- |
| `targets` | `combined-test/selected/first.yml` and `combined-test/selected/second.yml`, separated by a newline |
| `config_file` | `combined-test/yamllint.yml`: line-length maximum 20, severity warning |
| `strict` | `true` |
| `format` | `parsable` |
| Unselected fixture | `combined-test/unselected/invalid.yml`: invalid tab indentation |
| Default-config control | Both selected files include a document marker and pass default configuration in strict mode with exit `0` |
| Invalid-fixture control | The unselected invalid file exits exactly `1` when explicitly linted |
| Argument assertion | All three options and exactly the two selected targets reach the real executable |
| Configuration assertion | The selected files, which pass the default configuration, emit line-length warnings with the supplied configuration |
| Exit assertion | The real executable returns exactly `2`, proving warning-only strict behavior |
| Output assertion | Both selected files have parsable line-length warnings; every output line belongs to one of those files and has that format |
| Invocation assertion | `combined-test/verified` is created only after all assertions succeed and must exist in the final step |

The verifier at `combined-test/bin/yamllint` forwards `--version` unchanged.
For the combined invocation it captures the real exit code, checks that it is
exactly `2`, validates the output, and only then returns success. Unexpected
statuses such as `0`, `1`, or `127` fail the test. Expected failures are never
unconditionally discarded with `|| true`.

All fixtures and verifier scripts are generated by the jobs in
`.circleci/test-deploy.yml`; they are not additional checked-in source files.

### CI evidence and release boundary

The workflow now invokes the existing ten jobs plus
`combined-parameters-test`. Record the commit SHA, pipeline URL, and each of
the eleven job results when this revision is run on CircleCI. Local replay of
shell steps is supplemental evidence, not proof of the Docker executors or a
successful CircleCI pipeline.

The #5486 inline source-testing model, pack executors, publishing Context,
and release filters are preserved. #5488 established the eleven-job gate;
Phase 5 above adds the four compatibility jobs and verifies the exact inline
continuation input. Downstream pack still gates production publish. Setup
pack remains a prerequisite for injection and does not wait for downstream tests.

### Release dependency checks (#5488)

The setup `orb-tools/continue` requires lint, setup pack, review, and
ShellCheck to succeed before injecting the source Orb and continuing.
Every setup job, integration test, and downstream pack accepts all tags.
Only production publish receives the `CIRCLECI_ORBS` Context.

| Pipeline input and prerequisite result | Downstream pack | Production publish |
| --- | --- | --- |
| Branch or PR; setup and all tests succeed | Runs | Excluded by branch filter |
| Non-release tag; setup and all tests succeed | Runs | Excluded by tag filter |
| Release tag; any setup prerequisite fails | Not reached through continue | Not reached |
| Release tag; any integration test fails or is canceled | Blocked | Blocked |
| Release tag; all tests succeed, downstream pack fails | Fails | Blocked |
| Release tag; setup, all tests, and downstream pack succeed | Succeeds | Eligible |

The release tag pattern remains `^v[0-9]+\.[0-9]+\.[0-9]+$`.
For example, `v2.0.0` matches, while `v2.0.0-rc.1` does not.
These are static configuration expectations, not evidence that failure or
release pipelines were executed. Actual publication also depends on the
existing Context permissions and CircleCI execution environment.

For release dependency verification, record the applied commit and the exact
configuration-expansion tool/version/command, retain source and fully
processed setup/downstream configurations, and compare their dependencies
and filters. Packing the Orb, injecting it, or resolving YAML anchors alone
is not a full CircleCI configuration expansion. If the processed view is
event-filtered, also retain a processed view that includes the release path;
a branch-only result without publish cannot verify that path.
Do not create a release tag just to test these dependencies.
For v2.1.0, the Phase 5 artifacts above provide this comparison; actual CI
completion and release outcomes remain separate records in #5492 and #5493.

Reference for exit codes:
[yamllint configuration: errors and warnings](https://yamllint.readthedocs.io/en/stable/configuration.html#errors-and-warnings).
