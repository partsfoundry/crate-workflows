- `arm.yml` counts a repository whose owner is in `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` as
  ours. It takes a `withhold` input that withholds arming without adding the dependency-review
  label. It takes an `environment` input, under which a caller also passes the environment's
  `AUTOMATION_APP_ID` and `AUTOMATION_APP_KEY` secrets by name. An adopter sets
  `CRATE_WORKFLOWS_OWN_ORGANIZATIONS` before it takes this release, or `arm.yml` fails and
  names it.
