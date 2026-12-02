# helpers/release-gate.jq: is one run of a listing a green run the release gate accepts?
#
# The input is an Actions runs listing; the output is true or false. A run counts when it is
# completed, its conclusion is success, its head is exactly $sha, it ran on main, and a push or a
# dispatch on main started it. A dispatch is the recovery for a push event GitHub lost: it runs the
# same jobs at the same commit, since no job of check.yml or proofs.yml runs on a push alone. A pull
# request run never counts, even at this SHA, because it tested the merge with its base, and a
# dispatch on another branch never counts, because only main is released.
any(.workflow_runs[]?;
	.status == "completed"
	and .conclusion == "success"
	and .head_sha == $sha
	and .head_branch == "main"
	and (.event == "push" or .event == "workflow_dispatch"))
