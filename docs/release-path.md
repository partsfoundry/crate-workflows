## The release path

`release.yml` runs on a dispatch naming a version. `gate` refuses while `docs/stranger-test.md`
reads `Last run: none`, since a stranger-test run must be on record before the first release, and
unless the check and proof runs at that exact commit are green. A green `mutation.yml` run there
must have tested every mutant, or found the tree unchanged since a green full run. Before a real
publish tags, `gate` refuses a dependency `cargo publish` cannot package (a git source, or a path
without a version), naming it and its manifest; a rehearsal lists them
(`helpers/publishable_dependencies.py`). `tag` creates `v<version>`, refusing a version the manifest
does not state or a tag that exists. A failed publish resumes on its own tag at this commit, and
no tag is moved or deleted (`helpers/existing_tag.py`).
`publish` runs last, in the `crates-io` environment (a person approves), gets
`id-token: write` and nothing else, and exchanges the OpenID Connect (OIDC) token for a temporary crates.io token
through trusted publishing. `dry-run` defaults to true, so a rehearsal publishes nothing and needs
no approval. With `publish=false` a real run tags and stops.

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
gate and approval as every later publish, then adds each owner in `helpers/crates-io-owners.txt` the
crate lacks; a dry run reports both. `helpers/publish-rehearsal.sh <manifest> [--token-present]`
runs the package build and the door by hand, with no credential, and publishes nothing.

### Release secrets

`release / tag` creates the tag as the release app named by `app.slug` in
`settings/repository-settings.json`, because the tags ruleset refuses every other actor. Two
organization secrets, visible to every crate repository, feed it:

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

`arm.yml` uses the same two secrets, and the caller passes both (`scaffold/caller-workflows/arm.yml` does). For it the app also needs pull requests and workflows write on the repository.

A release reaches a crate repository through the canary first: [testing-a-release.md](testing-a-release.md).
