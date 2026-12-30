- The stranger test belongs to a release: the weekly `stranger cadence` job, the
  `stranger-cadence` input, `script/stranger-due` and the 28-day cadence leave the template, so
  callers lose a weekly job and an input; no required check and no repository setting changes. A
  real publish's release workflow gains a `stranger` job whose gate refuses when
  `docs/stranger-test.md` has no run, when the tested commit is no ancestor of the release, or
  when the README or the public interface changed since it; a named correction of a finding
  passes, and a release whose README and public interface equal those of the last tested version
  needs no new run. A `Correction:` line covers its file until a release ships it. When a release
  tag (`v<version>` or `<crate>-v<version>`, without a pre-release suffix) before the release commit
  has a record that holds the line, the line covers the file only as that release shipped it, and a
  later change needs a new line or a new run. The record names the date as `Last run: YYYY-MM-DD`,
  the tag or commit tested
  as `Tested: <tag or commit>`, and each correction as `Correction: <path> answers <finding>`, where a
  numbered finding reads `finding <number> of YYYY-MM-DD`. A
  record without a tag or commit counts as no run at the next release.
  `helpers/name_census_json.py` adds a fingerprint of each public declaration, which the gate
  compares (#631).
