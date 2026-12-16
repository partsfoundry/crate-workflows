# When a shared engine grows

Provisional name. This document records the rule for growing a shared engine. It also records the
verdict on the seven counterpart rows that
[nifeos/record#619](https://github.com/nifeos/record/issues/619) left undecided, where a nife helper
and a template engine compute something close. The question for each row is whether the engine
grows to cover the helper.

## The test

A row is worth doing when all three answers are yes.

1. Do the two files answer one question about one input? A gate and a recorder that read the same
   workflows are still two questions.
2. Would the rule the grown engine states be one a crate repository must also meet? The template
   serves crate repositories, so a rule nife needs and they do not is nife's rule.
3. Would the grown file hold one reader and one list of rules, or a second reader and a second data
   model? A file that carries both is two engines sharing a name.

A row that fails the test stays in nife. Where the parts that repeat are already shared, the helper
calls the pinned engine and keeps only its own data. `helpers/ci_job_times.py` already does that
with the pinned `job_budget.py` for the job parser, the budget and the warning line.

## The one growth

`helpers/workflow_shape.py` is the workflow-file lint. On 2026-12-16 it gained a fourth rule in the
shape the past three use. It reads every reusable workflow and parses jobs and steps by indentation
with no YAML library. One rule refuses a job that runs `cargo publish` without the name gate above
its first command. A rule about a workflow file is its subject, and it takes one more.

`helpers/workflow_swallows.py` is the same subject. It reads the workflows by indentation, finds
every step and every `continue-on-error`, and refuses three things.

- A swallow with no label saying where the failure goes.
- A `re-raised` or `reported` label that nothing later in the job reads.
- A pipeline into `tee` without `pipefail`.

The labels are the engine's own vocabulary, and the file holds no nife data, so its scope column in
the issue should read `G` and not `M`.

The growth would enforce two rules that nothing enforces today.

- A caller may not silence a shared gate at the call site. Its own workflow can carry
  `continue-on-error: true` on the job that calls a reusable workflow, and every job in the template
  goes red inside a run the caller has told GitHub to ignore. `AGENTS.md` states the rule: a
  workflow that swallows a failure says where the failure goes. [nife-gates.md](nife-gates.md)
  records it as the template's own `script/lint`. No check on `main` reads a caller's workflow for
  it, and `script/lint` does not run this rule over the template's own files either.
- A pipeline into `tee` in a caller's workflow keeps its status, or the step says `shell: bash` and
  the runner adds `-o pipefail`.

The evidence comes from running nife's helper, unchanged, over this tree on 2026-12-16. It read 35
workflows, 112 labeled `continue-on-error` steps and 10 `tee` pipelines with `pipefail`, and found
nothing. Over all 11 caller workflows in `scaffold/` it found nothing and saw no swallow.

The rule runs in `check` beside the other caller-facing checks, because that job reads the caller's
checkout. `helpers/workflow_shape.py` needs a way to name which rules judge which tree. The
reusable-workflow rules judge the template's own files: a `workflow_call` entry, permissions, the
lag job first, and the name gate before a publish. The swallow rule judges both the template's
files and a caller's. That is a rule list and a selector, not a second engine, and the selftest
gains a good and a bad fixture for each new finding.

## Order

1. `helpers/workflow_shape.py` grows the swallow rule, and `check` runs it over the caller's
   workflows. This is the only row worth a template change: it needs no new workflow, no token, no
   data file, and no caller edit.
2. In nife, `helpers/crate_release.py` becomes a caller of the pinned `standalone.py` for the file,
   license, notice, manifest and vocabulary checks. It keeps its own columns beside them: the
   milestone proof table, the publish allowlist and the `Cargo.lock` stage. No template change is
   needed for this. It ends a duplication of the license and notice rules that is already two files
   wide. The two files agree today because both came from the same ruling, and `strip_name_blocks`
   makes the input the one the engine expects.

## The rows that stay

| nife helper | template engine | why it stays |
|---|---|---|
| `helpers/ci_job_times.py` | `helpers/job_budget.py` | The engine ends a job that overran its budget; the helper is the record of where merge-group time goes. The record is one tree's on purpose: its `--repo` mode reads a crate repository's runs into this tree's metrics, so a slow template job shows up in one place rather than in nine. Growing the gate would add a nightly recorder, a CSV (comma-separated values) schema, a 13-week fold and an issue filer to it, and would put the record in every crate repository, which is the outcome milestone 887 refused. |
| `helpers/crate_release.py` | `helpers/standalone.py` | The helper reads a predicted copy of a crate that is about to leave: `Name:` blocks blanked, workspace keys inlined, then the license, manifest and vocabulary checks. The engine reads the crate as it stands and keeps a `Name:` block, exempting only its paragraph. Growing the engine to judge a tree that does not exist would enforce nife's release record (the `## What is proven` table, the allowlist) in every crate repository. |
| `helpers/rust_source.py` | `helpers/unsafe_scan.py` | The engine refuses any `unsafe` in a crate that publishes fuzz crash inputs; a crate repository may carry `unsafe` lawfully, and its driver crates do. A census there has no ceiling to hold, and a ratchet over it would be a new rule for the estate rather than a move. The helper's other subjects (code lines, comment lines, the trust-boundary census) are measurements of nife's own tree. |
| `helpers/heavy_slot.py` | `helpers/kani_shards.py` | The helper bounds the sum of heavy jobs on one developer machine with `flock` slots, memory units and a ticket order, and it turns itself off under `GITHUB_ACTIONS`, where a runner is one job on one machine. The engine balances a crate's Kani harnesses across a job matrix by measured seconds. Neither has the other's subject, and a pool on a runner shares nothing. |
| `helpers/fuzz-heartbeat.py` | `helpers/fuzz_watch.py` | The helper checks nife's continuous fuzz host contract: one `fuzz-YYYY-MM-DD` release a day, an `ok` window, the report's `Filer:` line, the parked count. A crate repository runs `cargo-fuzz` from the weekly workflow and publishes no release, so the contract has no counterpart there. The engine already answers the crate-side question, including a workflow that GitHub or a person disabled. |
| `script/cadence-check` | `helpers/weekly_issue.py` | The engine runs inside the weekly run it would have to watch, so it cannot report a weekly that stopped. That is the defect `script/cadence-check`'s header refuses to build into: a watcher hosted in its subject dies the same way. The subject (a scheduled result stopped arriving) belongs to a watch hosted outside the schedules, which is `helpers/fuzz_watch.py`'s shape: one scheduled job in this repository, the organization's runs read from outside, one issue. That is a new engine, and it belongs to the other half of nifeos/record#619, not to this engine. |

## What this leaves open

- The names here are provisional: the document's, and the engine name if its rule list needs one.
- A crate repository's own scheduled workflows have no liveness check, and this document does not
  give them one. The shape exists (`helpers/fuzz_watch.py` reads the organization from outside);
  the decision to run it over every caller is a new engine and a token, and it takes its own issue.
- `helpers/crate_release.py` and `helpers/standalone.py` hold the license and notice rules twice
  until the nife change in the order above lands. A change to either rule lands in both until then.
