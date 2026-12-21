#!/bin/sh
# shellcheck shell=sh
#
# helpers/settings-main-selftest.sh: runs script/apply-settings (dry run) and script/check-settings
# end to end, against the real settings file, a stand-in `gh` and a stand-in crates.io, so the
# topics, the description and the homepage each reach the output of the whole script and not only
# their helper functions. Run it from the repository root: sh helpers/settings-main-selftest.sh

set -eu

cd "$(dirname "$0")/.."
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
fail=0
repo=partsfoundry/rsext4

# The stand-in answers `gh api` from the files in $work: live.json for the repository read, cargo.toml
# for the raw Cargo.toml, an empty list for a list and an empty object for anything else.
mkdir "$work/bin" "$work/py" "$work/crates"
cat >"$work/bin/gh" <<'STUB'
#!/bin/sh
for last; do :; done
if [ -n "${STUB_WORKFLOWS_ERROR:-}" ]; then
	case "${last%%\?*}" in
	repos/partsfoundry/rsext4/actions/workflows)
		printf 'gh: Resource not accessible by integration (HTTP 403)\ngh: This API operation needs the "repo" scope.\n' >&2
		exit 1 ;;
	esac
fi
if [ -n "${STUB_RUNS:-}" ]; then
	path="${last%%\?*}"
	case "$path" in
	repos/partsfoundry/rsext4/actions/workflows) cat "$STUB_RUNS/workflows.json"; exit 0 ;;
	repos/partsfoundry/rsext4/actions/workflows/1/runs) cat "$STUB_RUNS/check-runs.json"; exit 0 ;;
	repos/partsfoundry/rsext4/actions/workflows/2/runs) cat "$STUB_RUNS/proofs-runs.json"; exit 0 ;;
	repos/partsfoundry/rsext4/actions/workflows/3/runs) cat "$STUB_RUNS/hold-runs.json"; exit 0 ;;
	repos/partsfoundry/rsext4/actions/runs/11/jobs) cat "$STUB_RUNS/check-jobs.json"; exit 0 ;;
	repos/partsfoundry/rsext4/actions/runs/12/jobs) cat "$STUB_RUNS/proofs-jobs.json"; exit 0 ;;
	repos/partsfoundry/rsext4/actions/runs/13/jobs) cat "$STUB_RUNS/hold-jobs.json"; exit 0 ;;
	esac
fi
case "$last" in
repos/partsfoundry/rsext4) cat "$STUB_DIR/live.json" ;;
repos/partsfoundry/rsext4/contents/Cargo.toml) cat "$STUB_DIR/cargo.toml" ;;
*/rulesets | *labels*) echo '[]' ;;
*) echo '{}' ;;
esac
STUB
chmod +x "$work/bin/gh"
printf '[package]\nname = "rsext4"\ndescription = "A stand-in description"\n' >"$work/cargo.toml"

# The crates.io stand-in: sitecustomize.py replaces urllib.request.urlopen for the crate endpoint,
# answering the JSON in $work/crates/<name>.json when it exists and a 404 otherwise. The real state
# of crates.io rsext4 is Starry-OS/rsext4, so the rule expects the empty homepage for this row.
cat >"$work/py/sitecustomize.py" <<'STUBPY'
import io
import os
import urllib.error
import urllib.request

PREFIX = 'https://crates.io/api/v1/crates/'
_real_urlopen = urllib.request.urlopen


def urlopen(request, *args, **kwargs):
    url = getattr(request, 'full_url', request)
    if isinstance(url, str) and url.startswith(PREFIX):
        if os.environ.get('STUB_CRATES_ERROR'):
            raise urllib.error.URLError('first line\nsecond line')
        name = url[len(PREFIX):]
        path = os.path.join(os.environ['STUB_DIR'], 'crates', name + '.json')
        if os.path.exists(path):
            with open(path, 'rb') as f:
                return io.BytesIO(f.read())
        raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
    return _real_urlopen(request, *args, **kwargs)


urllib.request.urlopen = urlopen
STUBPY
printf '{"crate": {"repository": "https://github.com/Starry-OS/rsext4"}}\n' \
	>"$work/crates/rsext4.json"

# check <label> <live topics as a JSON list> <live description> <live homepage as JSON>
#       <metadata.topics wanted: yes|no> <metadata.description wanted: yes|no>
#       <metadata.homepage wanted: yes|no> [output must name]
check() {
	printf '{"topics": %s, "description": "%s", "homepage": %s}\n' "$2" "$3" "$4" >"$work/live.json"
	rc=0
	out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
		python3 script/check-settings "$repo" 2>&1)" || rc=$?
	# Exit 0 is a match and 1 is a difference; anything else, or a traceback, is a crash.
	if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s' "$out" | grep -q 'Traceback'; then
		echo "settings-main selftest: $1: check-settings crashed (exit $rc):" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
	for pair in "topics:$5" "description:$6" "homepage:$7"; do
		key="metadata.${pair%%:*}"
		want="${pair##*:}"
		if printf '%s' "$out" | grep -q "$key"; then got=yes; else got=no; fi
		if [ "$got" != "$want" ]; then
			echo "settings-main selftest: $1: finding for $key is '$got', wanted '$want'" >&2
			fail=1
		fi
	done
	needle="${8:-}"
	if [ -n "$needle" ] && ! printf '%s' "$out" | grep -q "$needle"; then
		echo "settings-main selftest: $1: the output does not name '$needle':" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
}

shared='"rust","no-std","formal-verification","kani"'
check "own and shared topics read back" "[$shared,\"filesystem\"]" "A stand-in description" '""' no no no
check "a lost own topic is reported" "[$shared]" "A stand-in description" '""' yes no no
check "an unlisted live topic is reported" "[$shared,\"filesystem\",\"riscv\"]" "A stand-in description" '""' yes no no
check "a changed description is reported" "[$shared,\"filesystem\"]" "Something else" '""' no yes no
check "a matching empty homepage is no finding" "[$shared,\"filesystem\"]" "A stand-in description" '""' no no no
check "a null homepage reads as empty" "[$shared,\"filesystem\"]" "A stand-in description" null no no no
check "a docs.rs link to another owner's crate is reported" "[$shared,\"filesystem\"]" "A stand-in description" '"https://docs.rs/rsext4"' no no yes "Starry-OS/rsext4"

# apply <label> <topic list wanted in the output> [extra arguments]
apply() {
	label="$1"
	want="$2"
	shift 2
	rc=0
	out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
		python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" "$@" 2>&1)" || rc=$?
	# A dry run refuses nothing, so it must exit 0 and show no traceback.
	if [ "$rc" != 0 ] || printf '%s' "$out" | grep -q 'Traceback'; then
		echo "settings-main selftest: apply-settings, $label: exit $rc, wanted a clean dry run:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
	if ! printf '%s\n' "$out" | grep -qF "topics will be $want"; then
		echo "settings-main selftest: apply-settings, $label: wanted 'topics will be $want' in:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
	if ! printf '%s\n' "$out" | grep -qF "metadata.homepage: ''"; then
		echo "settings-main selftest: apply-settings, $label: wanted the empty homepage in:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
}

apply "shared and own topics" "['rust', 'no-std', 'formal-verification', 'kani', 'filesystem']"
apply "a --topic is added last" "['rust', 'no-std', 'formal-verification', 'kani', 'filesystem', 'extra']" --topic extra

# A Cargo workspace needs every member passed with --member. The root manifest is temporarily the
# workspace fixture, which the stand-in `gh` serves as the repository's Cargo.toml.
cp "$work/cargo.toml" "$work/cargo.toml.single"
cp fixtures/settings-runs/workspace-Cargo.toml "$work/cargo.toml"
printf '{"topics": [%s, "filesystem"], "description": "A stand-in description", "homepage": ""}\n' \
	"$shared" >"$work/live.json"
refusal='partsfoundry/rsext4 is a workspace of ext4_server, rsext4_volume, ext4_server_program, ext4_oracle; pass each with --member'

rc=0
out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 2 ] || ! printf '%s\n' "$out" | grep -qxF "$refusal"; then
	echo "settings-main selftest: check-settings, a workspace without --member: exit $rc, wanted 2 and the refusal:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

rc=0
out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/check-settings "$repo" \
	--member ext4_server --member rsext4_volume \
	--member ext4_server_program --member ext4_oracle 2>&1)" || rc=$?
if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s\n' "$out" | grep -qF "$refusal"; then
	echo "settings-main selftest: check-settings, a workspace with its members: exit $rc, wanted 0 or 1 and no refusal:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

rc=0
out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || ! printf '%s\n' "$out" | grep -qxF "$refusal"; then
	echo "settings-main selftest: apply-settings, a workspace without --member: exit $rc, wanted 1 and the refusal:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

rc=0
out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" \
	--member ext4_server --member rsext4_volume \
	--member ext4_server_program --member ext4_oracle 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -qF "$refusal"; then
	echo "settings-main selftest: apply-settings, a workspace with its members: exit $rc, wanted a clean dry run:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
mv "$work/cargo.toml.single" "$work/cargo.toml"

# The comparison reads the newest completed run of the workflow each required check names. The
# fixture run reports `check-member / fmt` and `proofs-member / kani`, so those two required checks
# for one crate have no matching job, while `hold / architect hold` matches its run.
printf '{"topics": [%s, "filesystem"], "description": "A stand-in description", "homepage": ""}\n' \
	"$shared" >"$work/live.json"
rc=0
out="$(STUB_DIR="$work" STUB_RUNS=fixtures/settings-runs PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, the run comparison: exit $rc, wanted 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for pair in "check / fmt:check-member / fmt" "proofs / kani:proofs-member / kani"; do
	context="${pair%%:*}"
	job="${pair##*:}"
	if ! printf '%s\n' "$out" | grep -F "required check '$context'" | grep -qF "$job"; then
		echo "settings-main selftest: the run comparison has no finding for '$context' naming '$job':" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done
if printf '%s\n' "$out" | grep -qF "required check 'hold / architect hold'"; then
	echo "settings-main selftest: the run comparison reports a finding for hold / architect hold, which the run has:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# The notice printers in main() escape a multi-line error so the annotation stays one line. An
# unreadable workflows list leaves one notice per required workflow (check, proofs, hold); a
# multi-line crates.io error reaches the homepage notice of each script.
printf '{"topics": [%s, "filesystem"], "description": "A stand-in description", "homepage": ""}\n' \
	"$shared" >"$work/live.json"

rc=0
out="$(STUB_DIR="$work" STUB_WORKFLOWS_ERROR=1 PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, an unreadable workflows list: exit $rc, wanted 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
got="$(printf '%s\n' "$out" | grep -c '^::notice::check-settings: ' || true)"
if [ "$got" != 3 ]; then
	echo "settings-main selftest: check-settings, an unreadable workflows list: $got notice lines, wanted 3:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for wf in check proofs hold; do
	if ! printf '%s\n' "$out" | grep -qF "workflow '$wf': the workflows of $repo could not be read: gh: Resource not accessible by integration (HTTP 403)%0Agh: This API operation needs the \"repo\" scope.; the required checks of that workflow are not compared with job names this run"; then
		echo "settings-main selftest: check-settings, an unreadable workflows list: no one-line notice for workflow '$wf':" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done
if printf '%s\n' "$out" | grep -q '^gh: This API operation needs'; then
	echo "settings-main selftest: check-settings, an unreadable workflows list: the error split onto its own line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

rc=0
out="$(STUB_DIR="$work" STUB_CRATES_ERROR=1 PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, a multi-line crates.io error: exit $rc, wanted 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
got="$(printf '%s\n' "$out" | grep -c '^::notice::check-settings: ' || true)"
if [ "$got" != 1 ] || ! printf '%s\n' "$out" | grep -qF '::notice::check-settings: could not ask crates.io about `rsext4` (crates.io could not answer about `rsext4`: the request failed (<urlopen error first line%0Asecond line>)); the homepage is not judged this run'; then
	echo "settings-main selftest: check-settings, a multi-line crates.io error: wanted one escaped homepage notice line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if printf '%s\n' "$out" | grep -q '^second line'; then
	echo "settings-main selftest: check-settings, a multi-line crates.io error: the error split onto its own line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

rc=0
out="$(STUB_DIR="$work" STUB_CRATES_ERROR=1 PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings, a multi-line crates.io error: exit $rc, wanted a clean dry run:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
got="$(printf '%s\n' "$out" | grep -c '^::notice::apply-settings: ' || true)"
if [ "$got" != 1 ] || ! printf '%s\n' "$out" | grep -qF '::notice::apply-settings: could not ask crates.io about `rsext4` (crates.io could not answer about `rsext4`: the request failed (<urlopen error first line%0Asecond line>)); the homepage is not judged this run'; then
	echo "settings-main selftest: apply-settings, a multi-line crates.io error: wanted one escaped homepage notice line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if printf '%s\n' "$out" | grep -q '^second line'; then
	echo "settings-main selftest: apply-settings, a multi-line crates.io error: the error split onto its own line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

[ "$fail" = 0 ] || exit 1
echo "settings-main selftest: ok"
