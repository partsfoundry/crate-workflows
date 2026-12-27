#!/bin/sh
# shellcheck shell=sh
#
# helpers/label-comment.sh: post label.yml's one finding comment, marker-guarded so a pull request
# gets it once, ever. Ported from nife's helpers/architect-label-comment.sh, with the crate
# repository's three rules in place of nife's five and the drain references dropped (a crate
# repository has no merge drain; the hold check itself keeps the label live).
#
# Out of the workflow file for the reason its nife original records: a YAML block literal breaks on
# a multi-line comment body written the way a human would write it. A plain script has no such
# constraint.
#
# Usage: helpers/label-comment.sh <pr-number> <owner/repo> <report>
#   <report>  the rule engine's output, one "rule: file: detail" line per match
#
# The report comes from the pull request, so it is quoted as an indented code block: Markdown, a
# mention or a comment marker in it is shown and does nothing. Carriage returns are deleted, and the
# report is cut to its first 20,000 bytes, which the paragraph after the block then says.
#
# Needs `gh` (GH_TOKEN) and `jq`. Never exits non-zero: a failed comment is logged and swallowed.
# No correction of error should ever be blocked from existing because a comment API call failed.

set -eu

pr_number="$1"
repo="$2"
report="$3"
marker="crate-architect-rules-finding"

existing="$(gh pr view "$pr_number" --repo "$repo" --json comments 2>/dev/null |
	jq -r --arg m "$marker" '[.comments[] | select(.body | contains($m))] | length' 2>/dev/null || echo 0)"

if [ "${existing:-0}" != "0" ]; then
	echo "label-comment: marker already on PR #$pr_number; not posting again"
	exit 0
fi

text="$(printf '%s\n' "$report" | tr -d '\r')"
cut_note=""
if [ "$(printf '%s' "$text" | wc -c)" -gt 20000 ]; then
	cut_note="The report was cut at 20,000 bytes; the logs of the jobs \`dependency\` and \`semver\` hold the rest. "
fi
quoted="$(printf '%s' "$text" | head -c 20000 | sed 's/^/    /')"

body_file="$(mktemp)"
trap 'rm -f "$body_file"' EXIT

cat >"$body_file" <<BODY
\`needs-architect\` was added because this diff matched a rule in \`.crate-workflows/helpers/architect-label-rules.py\`. The findings:

$quoted

${cut_note}The three rules this repository keeps are a dependency new to the crate's graph (a package the base takes from another source is new too, and a manifest that says something the rule does not read is a finding), and a major break \`cargo-semver-checks\` reports against the previous release that this pull request introduces (a break already on the base branch does not count), and a change to \`.github/repository-settings.toml\` that deletes the file, adds a first file that does not match its table row, changes the profile other than \`unpublished-crate\` to \`published-crate\`, or adds an \`actions_allowed\` pattern. What each finding means is in that file's docstring. A ruling that is already given releases the hold only through \`agents/repo-owner/scripts/ruling.py release <owner>/<repo>#<N>\` in a checkout of nifeos/agent_workflow at current \`main\`, after a final review at the current head that lists each ruled change (nifeos/agent_workflow \`skills/writing/SKILL.md\`, "Release a hold under a ruling"); \`script/record-ruling $pr_number --text '<the ruling>'\` is for the architect's own ruling on the pull request. Removing \`needs-architect\` by hand does not stick, because the labeler re-fires on the next push while a rule still fires. "False positive, nothing like that moved" is a ruling like any other.

<!-- $marker -->
BODY

if gh pr comment "$pr_number" --repo "$repo" --body-file "$body_file" >/dev/null 2>&1; then
	echo "label-comment: posted the finding on PR #$pr_number"
else
	echo "label-comment: could not post the finding comment on PR #$pr_number." >&2
	echo "label-comment: not fatal. The label itself is still on the pull request." >&2
fi
exit 0
