## Organization variables

`helpers/organization_variables.py` is the one reader of an organization's facts. Each fact comes
from a GitHub Actions organization variable whose name starts with `CRATE_WORKFLOWS_`. The seven
names and their formats are provisional.

| key | variable | format and example |
|---|---|---|
| `team_slug` | `CRATE_WORKFLOWS_TEAM` | one team slug matching `^[A-Za-z0-9][A-Za-z0-9_.-]*$`, for example `crate-maintainers` |
| `app_slug` | `CRATE_WORKFLOWS_APP_SLUG` | one GitHub App slug matching the same pattern, for example `partsfoundry-smelter` |
| `tag_bypass_actor_id` | `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID` | one positive decimal integer, for example `5911990`; it becomes the integration actor ID of the tag ruleset bypass |
| `environment_reviewers` | `CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS` | comma-separated GitHub user logins, each `^(?:[A-Za-z0-9]\|[A-Za-z0-9][A-Za-z0-9-]{0,37}[A-Za-z0-9])$`, for example `calef` |
| `crates_io_owners` | `CRATE_WORKFLOWS_CRATES_IO_OWNERS` | comma-separated crates.io owners, each a GitHub login as above or `github:<org>:<team>` where org and team match `^[A-Za-z0-9][A-Za-z0-9_.-]*$`, for example `calef,github:partsfoundry:crate-maintainers` |
| `own_organizations` | `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` | comma-separated GitHub organization names matching `^[A-Za-z0-9][A-Za-z0-9_.-]*$`, for example `nifeos,partsfoundry` |
| `own_repositories` | `CRATE_WORKFLOWS_OWN_REPOSITORIES` | comma-separated exact `owner/name` pairs, each half matching `^[A-Za-z0-9][A-Za-z0-9_.-]*$`, for example `partsfoundry/crate-workflows,nifeos/moho_abi` |

A comma-separated list strips surrounding whitespace from each token. It refuses an empty token, a
duplicate token and a list with no tokens. A single value is stripped, and an empty value is an
error. A reader that needs all seven facts requires all seven variables. A reader that needs one
fact requires only that fact's variable.

### Where a value comes from

Sources apply in this order, and the first present one wins:

1. an explicit value from the local `--org-variable` option (arriving with
   partsfoundry/crate-workflows#602);
2. a non-empty value in the environment, because GitHub Actions presents an unset `vars.NAME` as
   an empty string;
3. a repository variable of the same name;
4. an organization variable;
5. the legacy settings values for the organizations the legacy settings name.

A repository variable overrides the organization variable, so the lowest level wins. This override
is allowed, and no run checks it.

The legacy fallback is allowed only for an organization that `settings/repository-settings.json`
names. At present those organizations are `partsfoundry` and `nifeos`. Any other organization has
no legacy fallback, and a missing variable there is an error.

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
read variables and report overrides (arriving with partsfoundry/crate-workflows#602). Without it,
the API call fails and the error names the endpoint, the error and the permission.

### Values to set

For `partsfoundry`:

- `CRATE_WORKFLOWS_TEAM=crate-maintainers`
- `CRATE_WORKFLOWS_APP_SLUG=partsfoundry-smelter`
- `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID=5911990`
- `CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS=calef`
- `CRATE_WORKFLOWS_CRATES_IO_OWNERS=calef,github:partsfoundry:crate-maintainers`
- `CRATE_WORKFLOWS_OWN_ORGANIZATIONS=nifeos,partsfoundry`
- `CRATE_WORKFLOWS_OWN_REPOSITORIES=nifeos/moho_abi`

For `nifeos`:

- `CRATE_WORKFLOWS_TEAM=crate-maintainers`
- `CRATE_WORKFLOWS_APP_SLUG=nife-smelter`
- `CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID=5053502`
- `CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS=calef`
- `CRATE_WORKFLOWS_CRATES_IO_OWNERS=calef,github:partsfoundry:crate-maintainers`
- `CRATE_WORKFLOWS_OWN_ORGANIZATIONS=nifeos,partsfoundry`
- `CRATE_WORKFLOWS_OWN_REPOSITORIES=partsfoundry/crate-workflows`

Each `CRATE_WORKFLOWS_OWN_REPOSITORIES` value changes no answer. For `partsfoundry`,
`nifeos/moho_abi` is the value the legacy settings already name. For `nifeos`,
`partsfoundry/crate-workflows` is `template.repository`, which already counts. `nifeos/moho_abi`
also counts because its owner is the organization judging.

An organization with no repository of its own in another organization sets
`CRATE_WORKFLOWS_OWN_REPOSITORIES=partsfoundry/crate-workflows`. That repository already counts as
its own, so the entry adds nothing. `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` then holds the
organization's own name.

### Migration status

The legacy values remain in `settings/repository-settings.json` and
`helpers/crates-io-owners.txt` until a later step removes them. The workflow behavior from this
reader arrives with partsfoundry/crate-workflows#601. The local `--org-variable` option, the
override report and the token permission arrive with partsfoundry/crate-workflows#602. Each later
part removes its own mark.

## Canary proof

Measured 2026-12-27 (UTC) with a temporary reusable workflow whose one job printed the value of `${{ vars.CRATE_WORKFLOWS_CANARY_PROOF }}`, called from a temporary branch of `nifeos/display`:

- A normal run (`workflow_dispatch`) printed `CRATE_WORKFLOWS_CANARY_PROOF=[nifeos]`: [run](https://github.com/nifeos/display/actions/runs/52092058581).
- A pull request from a fork, with a caller on `pull_request`, printed `CRATE_WORKFLOWS_CANARY_PROOF=[]` (the value is empty), and with a caller on `pull_request_target` it printed `CRATE_WORKFLOWS_CANARY_PROOF=[nifeos]`: [pull_request run](https://github.com/nifeos/display/actions/runs/52092148503), [pull_request_target run](https://github.com/nifeos/display/actions/runs/52092232977).
- A Dependabot pull request, with a caller on `pull_request`, printed `CRATE_WORKFLOWS_CANARY_PROOF=[nifeos]`: [run](https://github.com/nifeos/display/actions/runs/52092408721).

The proof records three measurements:

- A job of a called reusable workflow prints a non-secret organization variable of the caller's
  organization.
- The same job on a pull request from a fork, under `pull_request` and `pull_request_target`:
  what it sees.
- The same job on a Dependabot pull request: what it sees.

The proof results replace `Not yet proven.` when they have been recorded.
