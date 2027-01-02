## Organization variables

`helpers/organization_variables.py` is the one reader of an organization's facts. Each fact comes
from a GitHub Actions organization variable whose name starts with `CRATE_WORKFLOWS_`. The six
names and their formats are provisional.

| key | variable | format and example |
|---|---|---|
| `team_slug` | `CRATE_WORKFLOWS_MAINTAINER_TEAM` | one maintainer team slug matching `^[A-Za-z0-9][A-Za-z0-9_.-]*$`, for example `crate-maintainers` |
| `app_slug` | `CRATE_WORKFLOWS_APP_SLUG` | one GitHub App slug matching the same pattern, for example `partsfoundry-smelter` |
| `tag_bypass_actor_id` | `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID` | one positive decimal integer, for example `5911990`; it becomes the integration actor ID of the tag ruleset bypass |
| `environment_reviewers` | `CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS` | comma-separated GitHub user logins, each `^(?:[A-Za-z0-9]\|[A-Za-z0-9][A-Za-z0-9-]{0,37}[A-Za-z0-9])$`, for example `calef` |
| `crates_io_owners` | `CRATE_WORKFLOWS_CRATES_IO_OWNERS` | comma-separated crates.io owners, each a GitHub login as above or `github:<org>:<team>` where org and team match `^[A-Za-z0-9][A-Za-z0-9_.-]*$`, for example `calef,github:partsfoundry:crate-maintainers` |
| `own_organizations` | `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` | comma-separated GitHub organization names matching `^[A-Za-z0-9][A-Za-z0-9_.-]*$`, for example `nifeos,partsfoundry` |

A comma-separated list strips surrounding whitespace from each token. It refuses an empty token, a
duplicate token and a list with no tokens. A single value is stripped, and an empty value is an
error. A reader that needs all six facts requires all six variables. A reader that needs one
fact requires only that fact's variable.

### Where a value comes from

Sources apply in this order, and the first present one wins:

1. an explicit value from the repeatable local `--org-variable NAME=VALUE` option; an unknown
   name or malformed option exits 2;
2. a non-empty value in the environment, because GitHub Actions presents an unset `vars.NAME` as
   an empty string;
3. a repository variable of the same name;
4. an organization variable;
5. the legacy settings values for the organizations the legacy settings name.

A repository variable overrides the organization variable, so the lowest level wins. This override
is allowed. `script/check-settings` prints a warning for each variable that both the organization
and the repository hold, and does not fail on it.

The legacy fallback is allowed only for an organization that `settings/repository-settings.json`
names. At present those organizations are `partsfoundry` and `nifeos`. Any other organization has
no legacy fallback, and a missing variable there is an error.

`helpers/own_crates.py` reads `own_organizations` and `crates_io_owners` for the labeler and the
release gate. The labeler receives both variables in `label.yml`, and the release gate receives
both in `release.yml`. A missing or failed answer holds the dependency at label time.

A missing, empty or malformed variable fails loudly. The message names the variable, the
organization and this page. The message forms are:

- `<VARIABLE> is not set for organization <org>; set it as an organization variable (see <DOCS_URL>)`
- `<VARIABLE> is empty for organization <org>; set it to a non-empty value (see <DOCS_URL>)`
- `<VARIABLE> for organization <org> is malformed: <reason> (see <DOCS_URL>)`

The reader's message carries no program name. Each caller prefixes it with its own program name.
A non-empty malformed value always fails, even when a legacy value exists. An empty environment
value counts as unset.

### Permissions

The release Apps need no variables permission. The reader reads organization and repository
variables through the GitHub API with `gh api`. Reading repository variables needs the repository
`Variables: read` permission. `SETTINGS_TOKEN` needs that permission for `script/check-settings` to
read variables and report overrides. Without it, the API call fails and the error names the
endpoint, the error and the permission.

Measured 2026-12-30 (UTC) with `SETTINGS_TOKEN` in `nifeos/moho_abi` and
`partsfoundry/crate-workflows-test`: both endpoints answered HTTP 200, the organization variables
were the six `CRATE_WORKFLOWS_*` names, and no repository variables were present.

### Values to set

Make each variable visible to all repositories of the organization (`gh variable set <NAME> --org <org> --visibility all`). The default of `gh` is `private`, which a public repository cannot read.

For `partsfoundry`:

- `CRATE_WORKFLOWS_MAINTAINER_TEAM=crate-maintainers`
- `CRATE_WORKFLOWS_APP_SLUG=partsfoundry-smelter`
- `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID=5911990`
- `CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS=calef`
- `CRATE_WORKFLOWS_CRATES_IO_OWNERS=calef,github:partsfoundry:crate-maintainers`
- `CRATE_WORKFLOWS_OWN_ORGANIZATIONS=nifeos,partsfoundry`

For `nifeos`:

- `CRATE_WORKFLOWS_MAINTAINER_TEAM=crate-maintainers`
- `CRATE_WORKFLOWS_APP_SLUG=nife-smelter`
- `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID=5053502`
- `CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS=calef`
- `CRATE_WORKFLOWS_CRATES_IO_OWNERS=calef,github:partsfoundry:crate-maintainers`
- `CRATE_WORKFLOWS_OWN_ORGANIZATIONS=nifeos,partsfoundry`

### Migration status

The legacy values remain in `settings/repository-settings.json` and
`helpers/crates-io-owners.txt` until a later step removes them. That step waits until every reader
that runs under a pull request from a fork has a tested answer for an empty variable.

## Canary proof

Measured 2026-12-27 (UTC) with a temporary reusable workflow whose one job printed the value of `${{ vars.CRATE_WORKFLOWS_CANARY_PROOF }}`, called from a temporary branch of `nifeos/display`. The reusable workflow was in `partsfoundry/crate-workflows`, and the variable was `nifeos` in nifeos and `partsfoundry` in partsfoundry, so `[nifeos]` is the value of the caller's organization:

- A normal run (`workflow_dispatch`) printed `CRATE_WORKFLOWS_CANARY_PROOF=[nifeos]`: [run](https://github.com/nifeos/display/actions/runs/52092058581).
- A pull request from a fork, with a caller on `pull_request`, printed `CRATE_WORKFLOWS_CANARY_PROOF=[]` (the value is empty), and with a caller on `pull_request_target` it printed `CRATE_WORKFLOWS_CANARY_PROOF=[nifeos]`: [pull_request run](https://github.com/nifeos/display/actions/runs/52092148503), [pull_request_target run](https://github.com/nifeos/display/actions/runs/52092232977).
- A Dependabot pull request, with a caller on `pull_request`, printed `CRATE_WORKFLOWS_CANARY_PROOF=[nifeos]`: [run](https://github.com/nifeos/display/actions/runs/52092408721).
