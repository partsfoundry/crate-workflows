## The release path

`release.yml` runs on a dispatch naming a version. On a real publish a `stranger` job refuses
unless the stranger-test record in the crate's `docs/stranger-test.md` covers the release, and
`tag` waits for it. The record names the date on a `Last run: YYYY-MM-DD` line and the tag or
commit tested on a `Tested: <tag or commit>` line; a record without a tag or commit counts as no
run. The job refuses when there is no run, when the tested commit is no ancestor of the release
commit, or when the crate's README or public interface changed since the tested commit. The
README is the manifest's `package.readme` path when that is a string, else `README.md` beside the
manifest, and the repository's root `README.md` too in a repository of several crates; a missing
README path is refused. A change that answers a finding of the run passes when the record names it
on a `Correction: <path> answers <finding>` line, where `<path>` is the repository-relative path of
the changed file. `<finding>` is `finding <number> of YYYY-MM-DD`, with the date of the report,
or an issue such as `owner/repository#<number>`. A `Correction:` line that the record at the tested
commit also holds belongs to an earlier run and is ignored. A `Correction:` line covers its file
until a release ships it. When a release tag (`v<version>` or `<crate>-v<version>`, without a
pre-release suffix) before the release commit has a record that holds the line, the line covers the
file only as that release shipped it. And a later change needs a new line or a new run. A release
whose README and public interface equal those of the last tested version needs no new run. The gate reads the public interface from the rustdoc JSON census at the tested
commit and the release commit, each public name with a fingerprint of its declaration. A tag-only
run creates the pre-release tag that the run tests, and a dry run publishes nothing, so neither
refuses on the record. `gate` refuses unless the check and proof runs at that exact commit are
green, and a green `mutation.yml` run there must have tested every mutant, or found the tree
unchanged since a green full run. Before a real publish tags, `gate` refuses a dependency
`cargo publish` cannot package (a git source, or a path without a version), naming it and its
manifest; a rehearsal lists them (`helpers/publishable_dependencies.py`). A dependency of ours is
one that the run-time rule's first two conditions approve. The repository's `full_name`, read from
GitHub, has an owner in one of our organizations, and its `.github/repository-settings.toml` on
its default branch gives a crate profile (`helpers/own_crates.py`). A path dependency with a version is judged too, and a name of
ours that a stranger holds on crates.io is judged when one of our organizations has a repository
named as the package with a crate profile. It refuses, or lists, a dependency of ours in the same
way when crates.io has no such package or names an owner that the organization's
`CRATE_WORKFLOWS_CRATES_IO_OWNERS` value does not (legacy fallback:
`helpers/crates-io-owners.txt` until the removal step;
[docs/organization-variables.md](organization-variables.md)) (`helpers/own_dependency_owners.py`). `tag` creates
`v<version>`, refusing a version the manifest does not state or a tag that exists. A failed
publish resumes on its own tag at this commit, and no tag is moved or deleted
(`helpers/existing_tag.py`).
`publish` runs last, in the `crates-io` environment (a person approves), gets
`id-token: write` and nothing else, and exchanges the OpenID Connect (OIDC) token for a temporary
crates.io token through trusted publishing. `dry-run` defaults to true, so a rehearsal publishes
nothing and needs no approval. With `publish=false` a real run tags and stops.

`rehearse` and `publish` both run the public-name gate before their first cargo command: the crate's
rustdoc JSON is the census (`helpers/name_census_json.py`), and every name it lists must carry a
`ratified` `Name:` block, or the step prints every unratified name and exits 1
(`helpers/name_block.py --ratified`). No switch enables it. A dry run refuses the same way and
uploads nothing; a real publish that refuses leaves its tag, and a re-dispatch at the same commit
after the blocks are ratified resumes it. [ratified-names.md](ratified-names.md) holds the record
and the refusal.

crates.io binds a trusted publisher only to a crate that already exists, so a crate's first publish
uses a token instead. `helpers/publish_mode.py` picks the door by whether the crate is on crates.io:
absent means the `crates-io` environment secret `CRATES_IO_FIRST_PUBLISH_TOKEN`. Its name is
provisional. The maintainer creates it limited to the crate name, with the `publish-new` and
`change-owners` scopes, for one day. The caller passes it by name
(`scaffold/caller-workflows/release.yml` does), since a called workflow sees only the secrets passed
to it, environment secrets included. Present means trusted publishing only, even if the secret is
still set. A failed lookup or a missing secret is a red job; nothing falls back. It passes the same
gate and approval as every later publish, then adds each owner in the organization's
`CRATE_WORKFLOWS_CRATES_IO_OWNERS` value the crate lacks (legacy fallback:
`helpers/crates-io-owners.txt` until the removal step;
[docs/organization-variables.md](organization-variables.md)); a dry run reports both.
`helpers/publish-rehearsal.sh <manifest> [--token-present]`
runs the package build and the door by hand, with no credential, and publishes nothing.

### Release secrets

`release / tag` creates the tag as the release app named by the organization's
`CRATE_WORKFLOWS_APP_SLUG` value (legacy fallback: the settings app slug until the removal step;
[docs/organization-variables.md](organization-variables.md)), because the tags ruleset refuses
every other actor. Two organization secrets, visible to every crate repository, feed it:

| secret | holds |
|---|---|
| `SMELTER_APP_ID` | the release app's ID |
| `SMELTER_PRIVATE_KEY` | a private key generated for the app (the whole Privacy-Enhanced Mail (PEM) file) |

The names carry no organization on purpose: each organization's store holds its own value under the
same name, so `nifeos` keeps the `nife-smelter` app's ID there and `partsfoundry` keeps the other
one's, and one workflow text reads either (`partsfoundry/crate-workflows#174`). Both are
organization secrets, and neither may be defined at repository level: a repository secret of either
name shadows the organization one silently, and the run then fails with a permission error that
names nothing.

The caller passes both (`scaffold/caller-workflows/release.yml` does). If either is missing the
job fails naming it; it never falls back to `github.token`. The app must also be installed on the
repository, with contents write.

`arm.yml` uses the two `SMELTER` secrets by default; when a caller passes `environment` and the two environment secrets `AUTOMATION_APP_ID` and `AUTOMATION_APP_KEY` by name from that environment, the acting jobs read the App identity from the environment instead. For it the app also needs pull requests and workflows write on the repository.

A release reaches a crate repository through the canary first: [testing-a-release.md](testing-a-release.md).

### The weekly release's changelog fold

The fold reads the release's `changelog.d/` fragments at the tag, so a released entry is the text
the tag held unless a refold names corrected text. A refold dispatch may name a commit on `main`
with `fragments-commit`, a provisional name, and that commit must be an ancestor of `main`. Its
text replaces the tag's for each shipped fragment the commit holds. A shipped name the commit lacks
keeps the tag's text. A fragment `main` added after the tag stays in `changelog.d/` for a later
release, and the fold never ships it. The fold refuses when a shipped fragment on `main` differs
from the text it would ship: the named commit's text where that commit holds the fragment, and the
tag's text otherwise. The tag and its release never change: the refold rewrites only the
`changelog-v<N>` branch and pull request. Dispatch the v36 refold with:

```sh
gh workflow run release-weekly.yml --ref main -f refold=v36 -f fragments-commit=<commit>
```

## Censusing callers before a refusing check

A release that adds or tightens a check that can refuse a caller's code censuses every caller's
main before the pull request that adds or tightens the check merges. The census runs the new or
tightened check over each caller and opens or updates one checklist issue in
partsfoundry/crate-workflows, with one line for each refused caller naming the file and the change.
Each pin bump then waits on a line that already exists, not on a red check nobody owns. A caller
whose fix needs a design, a decision or more than the pin move still gets its own issue.

From a checkout of this repository with `gh` authenticated, run:

```sh
python3 helpers/check_census.py census --check ordinals --version v<N> --file-issue \
  --org partsfoundry --org nifeos --notes-file /tmp/census-notes.md
```

`helpers/check_census.py` (provisional name) reads `settings/repository-settings.json` for the
template identity and `repositories_elsewhere`. Repeatable `--org OWNER` names the served
organizations, and one of `--org` or `--repo` is required; each `repositories_elsewhere` entry is
always censused ([docs/organization-variables.md](organization-variables.md)). It lists
every repository of the served organizations whose workflows call the template workflow that runs
the check, `check.yml` by default and `--workflow` for another. It skips the template repository
and any private or archived repository. It clones each caller's default branch into a temporary
directory. For a naming check, for each crate manifest the workflow names (`manifest-path`, default
`Cargo.toml`), it runs the check over the crate's tracked `.rs` files after
`helpers/naming_exempt_paths.py`. For
`service_model` it also runs the prose check over every non-exempt tracked file. That check skips a
stranger run report, as it does in `check / standalone`. `--repo <owner>/<name>` limits the run to
named callers. `--check` names one refusing check: the ten naming checks `ordinals`, `spelled_out`,
`unit_symbols`, `access_widths`, `british_spelling`, `service_model`, `contract_names`,
`question_shape`, `register_names` or `error_names`, or `caller_permissions`. `caller_permissions`
runs `helpers/caller_permissions.py` once per caller repository, not per manifest, with the
arguments `check / supply-chain` uses: `--workflow release.yml`, `--workflows-dir` naming this
checkout's `.github/workflows` and `--callers` naming the clone's `.github/workflows`. Each line on
standard error is one finding. The checklist line asks for the missing permission in the named file
and job, not for a rename. A refusing check outside this list joins `CHECKS` in the same pull request that
adds it. Until it does, the release cannot claim a census.

`check / tests (32-bit)` is the exception, because the helper runs no crate's code. Its census is
`helpers/tests-32-bit.sh` run by hand over each caller's default branch, for each manifest the
caller's workflow names. A person files one checklist issue in partsfoundry/crate-workflows, before
the pull request that adds or tightens the check merges, with one line for each repository with a
red manifest, naming the manifest and the change, and the `changelog.d/` fragment links it. A
repository whose fix needs a design, a decision or more than the pin move, such as whether the
crate supports 32-bit targets, still gets its own issue. The checklist issue carries a
`Waits for:` line while a line is unticked, and its owner closes it when every line is ticked.

The changelog fragment sentence cap is an exception too, because it reads `changelog.d/` and no Rust file. Its census is `helpers/changelog_fragments.py caps` run by hand over the `changelog.d/` beside each manifest that a caller's workflow names.

Without `--file-issue` the run reports and exits 1 when any caller is refused. With it, the run
opens or updates one checklist issue in partsfoundry/crate-workflows, marked
`<!-- check-census: <check> -->`, with one line for each refused caller naming the file and
change, or for `caller_permissions` the missing permission in the named file and job. The issue
carries a `Waits for:` line while a line is unticked. A caller whose fix needs a design, a
decision or more than the pin move gets its own `triaged` issue in its repository instead when
`--own-issue <owner>/<name>` names it. A caller with an open issue
of its own for the check keeps that issue and gets no line. A caller whose own issue cannot be
read or filed stays on the checklist, and the run exits 1. A full census of every served
organization (`--org` without `--repo`) replaces every line whose owner was named with `--org`. It
closes the checklist issue when no caller line remains. A run narrowed with `--repo` changes or
removes only the lines of the callers it censused and leaves the others; it never closes the issue
for the others. A rerun rewrites the lines only when the refused findings change and
adds a comment; when a caller's main moves but the lines are unchanged, the census refreshes the
commit and title without a comment. Filing the checklist needs write access to the issues of
partsfoundry/crate-workflows, and `--own-issue` needs write access to each named caller's
issues. A caller the census cannot judge exits 2, and no issue is touched on that run.

Put the checklist issue link, and any caller's own issue link, in the release notes. The
`--notes-file` output is the sentence for the `changelog.d/` fragment or the `## Unreleased`
section that ships with the check. The weekly release publishes those entries as its notes. Link
the checklist issue the census files, and the closed rename issues of callers whose renames
already landed.
