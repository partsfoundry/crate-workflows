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
repo=partsfoundry/crate-workflows-test

# The stand-in answers `gh api` from the files in $work: live.json for the repository read, cargo.toml
# for the raw Cargo.toml, STUB_LABELS for the labels read, an empty list for a list and an empty
# object for anything else. STUB_LOG, when set, logs every invocation as method, path, arguments and
# request body (the body is read from standard input only when --input is among the arguments).
mkdir "$work/bin" "$work/py" "$work/crates"
cat >"$work/bin/gh" <<'STUB'
#!/bin/sh
args_line="$*"
if [ "${1:-}" = api ]; then shift; fi
method=GET
path=
has_input=0
prev=
for a in "$@"; do
	if [ "$prev" = method ]; then method="$a"; prev=; continue; fi
	if [ "$prev" = option ]; then prev=; continue; fi
	case "$a" in
	--method|-X) prev=method ;;
	--input) has_input=1; prev=option ;;
	-f|-F|--field|--raw-field|--header|-H|--jq|-q) prev=option ;;
	-*) ;;
	*) if [ -z "$path" ]; then path="$a"; fi ;;
	esac
done
body=
if [ "$has_input" = 1 ]; then
	body="$(cat)"
fi
if [ -n "${STUB_LOG:-}" ]; then
	printf '%s\t%s\t%s\t%s\n' "$method" "$path" "$args_line" "$body" >>"$STUB_LOG"
fi
base="${path%%\?*}"
if [ -n "${STUB_WORKFLOWS_ERROR:-}" ]; then
	case "$base" in
	repos/partsfoundry/crate-workflows-test/actions/workflows)
		printf 'gh: Resource not accessible by integration (HTTP 403)\ngh: This API operation needs the "repo" scope.\n' >&2
		exit 1 ;;
	esac
fi
if [ -n "${STUB_RUNS:-}" ]; then
	case "$base" in
	repos/partsfoundry/crate-workflows-test/actions/workflows) cat "$STUB_RUNS/workflows.json"; exit 0 ;;
	repos/partsfoundry/crate-workflows-test/actions/workflows/1/runs) cat "$STUB_RUNS/check-runs.json"; exit 0 ;;
	repos/partsfoundry/crate-workflows-test/actions/workflows/2/runs) cat "$STUB_RUNS/proofs-runs.json"; exit 0 ;;
	repos/partsfoundry/crate-workflows-test/actions/workflows/3/runs) cat "$STUB_RUNS/hold-runs.json"; exit 0 ;;
	repos/partsfoundry/crate-workflows-test/actions/runs/11/jobs) cat "$STUB_RUNS/check-jobs.json"; exit 0 ;;
	repos/partsfoundry/crate-workflows-test/actions/runs/12/jobs) cat "$STUB_RUNS/proofs-jobs.json"; exit 0 ;;
	repos/partsfoundry/crate-workflows-test/actions/runs/13/jobs) cat "$STUB_RUNS/hold-jobs.json"; exit 0 ;;
	esac
fi
if [ -n "${STUB_LABELS_ERROR:-}" ]; then
	case "$base" in
	repos/partsfoundry/crate-workflows-test/labels)
		printf 'gh: label read failed (HTTP 500)\n' >&2
		exit 1 ;;
	esac
fi
if [ -n "${STUB_VARIABLES_ERROR:-}" ]; then
	case "$base" in
	repos/partsfoundry/crate-workflows-test/actions/organization-variables|repos/partsfoundry/crate-workflows-test/actions/variables)
		printf 'gh: Resource not accessible by integration (HTTP 403)\n' >&2
		exit 1 ;;
	esac
fi
case "$base" in
repos/partsfoundry/crate-workflows-test) cat "$STUB_DIR/live.json" ;;
repos/partsfoundry/crate-workflows-test/contents/Cargo.toml) cat "$STUB_DIR/cargo.toml" ;;
repos/partsfoundry/crate-workflows-test/contents/.github/repository-settings.toml)
	if [ -n "${STUB_REPOSITORY_SETTINGS_ERROR:-}" ]; then
		printf 'gh: repository settings read failed (HTTP 500)\n' >&2
		exit 1
	fi
	if [ -n "${STUB_REPOSITORY_SETTINGS_MISSING:-}" ]; then
		printf 'gh: Not Found (HTTP 404)\n' >&2
		exit 1
	fi
	if [ -n "${STUB_REPOSITORY_SETTINGS:-}" ]; then
		cat "$STUB_REPOSITORY_SETTINGS"
		exit 0
	fi
	cat "$STUB_DIR/default-repository-settings.toml"
	exit 0 ;;
repos/partsfoundry/crate-workflows-test/labels)
	if [ -n "${STUB_LABELS:-}" ]; then cat "$STUB_LABELS"; else echo '[]'; fi ;;
repos/partsfoundry/crate-workflows-test/labels/*) echo '{}' ;;
repos/partsfoundry/crate-workflows-test/actions/organization-variables)
	if [ -n "${STUB_ORG_VARIABLES:-}" ]; then
		cat "$STUB_ORG_VARIABLES"
	else
		echo '{"total_count": 0, "variables": []}'
	fi ;;
repos/partsfoundry/crate-workflows-test/actions/variables)
	if [ -n "${STUB_REPO_VARIABLES:-}" ]; then
		cat "$STUB_REPO_VARIABLES"
	else
		echo '{"total_count": 0, "variables": []}'
	fi ;;
repos/partsfoundry/crate-workflows-test/rulesets)
	if [ "$method" = POST ]; then echo '{}'; else echo '[]'; fi ;;
repos/partsfoundry/crate-workflows-test/code-scanning/default-setup)
	if [ -n "${STUB_CODE_SCANNING_OFF:-}" ]; then
		echo '{"state": "not-configured"}'
	else
		echo '{"state": "configured"}'
	fi ;;
repos/partsfoundry/crate-workflows-test/code-scanning/analyses)
	if [ -n "${STUB_CODE_SCANNING_OFF:-}" ]; then
		printf 'gh: no analysis found (HTTP 404)\n' >&2
		exit 1
	fi
	echo '[{"id": 1}]' ;;
*/rulesets | *labels*) echo '[]' ;;
*) echo '{}' ;;
esac
STUB
chmod +x "$work/bin/gh"
printf '[package]\nname = "crate-workflows-test"\ndescription = "A stand-in description"\n' >"$work/cargo.toml"
printf 'profile = "published-crate"\ntopics = ["filesystem"]\n' >"$work/default-repository-settings.toml"

# The crates.io stand-in: sitecustomize.py replaces urllib.request.urlopen for the crate endpoint,
# answering the JSON in $work/crates/<name>.json when it exists and a 404 otherwise. The
# stand-in answers for crate-workflows-test with another owner's repository, so the rule
# expects the empty homepage for this repository.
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
printf '{"crate": {"repository": "https://github.com/example/crate-workflows-test"}}\n' \
	>"$work/crates/crate-workflows-test.json"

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
check "a docs.rs link to another owner's crate is reported" "[$shared,\"filesystem\"]" "A stand-in description" '"https://docs.rs/crate-workflows-test"' no no yes "example/crate-workflows-test"

# Code scanning is on when default setup is configured and off when default setup is not configured
# and the analyses read answers 404 with no analysis found.
printf '{"topics": [%s, "filesystem"], "description": "A stand-in description", "homepage": ""}\n' \
	"$shared" >"$work/live.json"
rc=0
out="$(STUB_DIR="$work" STUB_CODE_SCANNING_OFF=1 PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	! printf '%s\n' "$out" | grep -qF 'security/code_scanning: file says True, repository has False'; then
	echo "settings-main selftest: check-settings, code scanning off: exit $rc, wanted 1 and the difference:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
rc=0
out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/check-settings "$repo" 2>&1)" || rc=$?
if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s\n' "$out" | grep -q 'Traceback' ||
	printf '%s\n' "$out" | grep -q 'security/code_scanning'; then
	echo "settings-main selftest: check-settings, code scanning on: exit $rc, wanted no code scanning line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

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
refusal='partsfoundry/crate-workflows-test is a workspace of ext4_server, rsext4_volume, ext4_server_program, ext4_oracle; pass each with --member'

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
if [ "$got" != 1 ] || ! printf '%s\n' "$out" | grep -qF '::notice::check-settings: could not ask crates.io about `crate-workflows-test` (crates.io could not answer about `crate-workflows-test`: the request failed (<urlopen error first line%0Asecond line>)); the homepage is not judged this run'; then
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
if [ "$got" != 1 ] || ! printf '%s\n' "$out" | grep -qF '::notice::apply-settings: could not ask crates.io about `crate-workflows-test` (crates.io could not answer about `crate-workflows-test`: the request failed (<urlopen error first line%0Asecond line>)); the homepage is not judged this run'; then
	echo "settings-main selftest: apply-settings, a multi-line crates.io error: wanted one escaped homepage notice line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if printf '%s\n' "$out" | grep -q '^second line'; then
	echo "settings-main selftest: apply-settings, a multi-line crates.io error: the error split onto its own line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# The label palette end to end. The stub serves STUB_LABELS for the label list, logs each request
# when STUB_LOG is set, and fails the read when STUB_LABELS_ERROR is set.
python3 - "settings/repository-settings.json" "$work" <<'PY'
import json, os, sys

settings = json.load(open(sys.argv[1]))
work = sys.argv[2]
palette = {k: v for k, v in settings['label_palette'].items() if not k.startswith('_')}
required = settings['labels']


def live(colors=None, descriptions=None, names=None, extra=()):
    colors = colors or {}
    descriptions = descriptions or {}
    out = []
    for entry in required:
        name = entry['name']
        if names is not None and name not in names:
            continue
        out.append({'name': name,
                    'color': colors.get(name, palette[name]),
                    'description': descriptions.get(name, entry['description'])})
    for name, color, description in extra:
        out.append({'name': name, 'color': color, 'description': description})
    return out


def dump(filename, labels):
    with open(os.path.join(work, filename), 'w') as f:
        json.dump(labels, f)


dump('labels-bad.json', live(colors={'blocked': '000001'},
                             extra=[('help wanted', '000002', 'help')]))
dump('labels-unknown.json', live(extra=[('mystery', '123456', 'unknown')]))
dump('labels-dry.json', live(colors={'blocked': '000001'},
                             extra=[('help wanted', '000002', 'help')]))
dump('labels-right.json', live(extra=[('help wanted', palette['help wanted'], 'help')]))
dump('labels-desc.json', live(descriptions={'blocked': 'wrong description'},
                              extra=[('help wanted', palette['help wanted'], 'help')]))
dump('labels-apply.json',
     live(names={e['name'] for e in required} - {'triaged'},
          extra=[('help wanted', '000003', 'help')]))
PY

python3 - "settings/repository-settings.json" "$work/declined-settings.json" <<'PY'
import json, sys

settings = json.load(open(sys.argv[1]))
settings['profiles']['published-crate']['declined'] = {
    'labels': 'judged by the repository own record, not this template'
}
with open(sys.argv[2], 'w') as f:
    json.dump(settings, f)
PY

printf '{"topics": [%s, "filesystem"], "description": "A stand-in description", "homepage": ""}\n' \
	"$shared" >"$work/live.json"

# (a) check-settings reports a wrong color of each kind and no missing second-kind label.
rc=0
out="$(STUB_DIR="$work" STUB_LABELS="$work/labels-bad.json" PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, label colors: exit $rc, wanted 0 or 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for line in "  - label blocked: color is 000001, file says 554400" \
	"  - label help wanted: color is 000002, file says 008672"; do
	if ! printf '%s\n' "$out" | grep -qxF "$line"; then
		echo "settings-main selftest: check-settings, label colors: wanted '$line' in:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done
if printf '%s\n' "$out" | grep -qF 'label bug'; then
	echo "settings-main selftest: check-settings, label colors: a missing second-kind label was reported:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# (b) check-settings reports an unknown live label.
rc=0
out="$(STUB_DIR="$work" STUB_LABELS="$work/labels-unknown.json" PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, unknown label: exit $rc, wanted 0 or 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if ! printf '%s\n' "$out" | grep -qxF "  - label mystery: not in the palette"; then
	echo "settings-main selftest: check-settings, unknown label: wanted the unnamed live label finding:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# (c) check-settings with labels declined prints the declined line, reports no label finding and
# makes no labels request.
: >"$work/log"
rc=0
out="$(STUB_DIR="$work" STUB_LABELS="$work/labels-bad.json" STUB_LOG="$work/log" \
	PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/check-settings "$repo" --settings "$work/declined-settings.json" 2>&1)" || rc=$?
if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, declined labels: exit $rc, wanted 0 or 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if ! printf '%s\n' "$out" | grep -qF 'labels: declined; '; then
	echo "settings-main selftest: check-settings, declined labels: no declined line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if printf '%s\n' "$out" | grep -qF '  - label '; then
	echo "settings-main selftest: check-settings, declined labels: reported a label finding:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if grep -qF 'repos/partsfoundry/crate-workflows-test/labels' "$work/log"; then
	echo "settings-main selftest: check-settings, declined labels: made a labels request:" >&2
	cat "$work/log" >&2
	fail=1
fi

# (d) apply-settings --labels-only --dry-run plans the two wrong colors, plans nothing when both are
# right, and names a description-only repair.
rc=0
out="$(STUB_DIR="$work" STUB_LABELS="$work/labels-dry.json" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --labels-only --dry-run 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings dry run, label colors: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
got="$(printf '%s\n' "$out" | grep -c '^apply-settings: (dry run) label ' || true)"
if [ "$got" != 2 ]; then
	echo "settings-main selftest: apply-settings dry run, label colors: $got label lines, wanted 2:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for line in "apply-settings: (dry run) label blocked (PATCH color 554400): repos/partsfoundry/crate-workflows-test/labels/blocked" \
	"apply-settings: (dry run) label help wanted (PATCH color 008672): repos/partsfoundry/crate-workflows-test/labels/help%20wanted"; do
	if ! printf '%s\n' "$out" | grep -qxF "$line"; then
		echo "settings-main selftest: apply-settings dry run, label colors: wanted '$line' in:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done

rc=0
out="$(STUB_DIR="$work" STUB_LABELS="$work/labels-right.json" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --labels-only --dry-run 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings dry run, matching labels: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
got="$(printf '%s\n' "$out" | grep -c '^apply-settings: (dry run) label ' || true)"
if [ "$got" != 0 ]; then
	echo "settings-main selftest: apply-settings dry run, matching labels: $got label lines, wanted 0:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if ! printf '%s\n' "$out" | grep -qxF 'apply-settings: dry run complete'; then
	echo "settings-main selftest: apply-settings dry run, matching labels: no dry run complete line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

rc=0
out="$(STUB_DIR="$work" STUB_LABELS="$work/labels-desc.json" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --labels-only --dry-run 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings dry run, label description: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
got="$(printf '%s\n' "$out" | grep -c '^apply-settings: (dry run) label ' || true)"
if [ "$got" != 1 ] || ! printf '%s\n' "$out" | grep -qxF 'apply-settings: (dry run) label blocked (PATCH description): repos/partsfoundry/crate-workflows-test/labels/blocked'; then
	echo "settings-main selftest: apply-settings dry run, label description: wanted one blocked description line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# A full apply-settings run executes the label step too: the same plan on the same fixture.
rc=0
out="$(STUB_DIR="$work" STUB_LABELS="$work/labels-dry.json" PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings full dry run: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
got="$(printf '%s\n' "$out" | grep -c '^apply-settings: (dry run) label ' || true)"
if [ "$got" != 2 ]; then
	echo "settings-main selftest: apply-settings full dry run: $got label lines, wanted 2:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# (e) a real labels-only run sends only label requests beside one read of the settings file: the
# GET, a color-only PATCH for help wanted and a POST for triaged.
: >"$work/log"
rc=0
out="$(STUB_DIR="$work" STUB_LABELS="$work/labels-apply.json" STUB_LOG="$work/log" \
	PATH="$work/bin:$PATH" python3 script/apply-settings "$repo" --labels-only 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings labels-only: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if ! printf '%s\n' "$out" | grep -qxF 'apply-settings: labels applied'; then
	echo "settings-main selftest: apply-settings labels-only: no labels applied line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if ! python3 - "$work/log" <<'PY'
import json, sys

rows = []
with open(sys.argv[1]) as f:
    for line in f:
        line = line.rstrip('\n')
        parts = line.split('\t')
        if len(parts) < 4:
            sys.exit(f'bad log line: {line!r}')
        rows.append((parts[0], parts[1], parts[2], '\t'.join(parts[3:])))
settings_path = 'repos/partsfoundry/crate-workflows-test/contents/.github/repository-settings.toml'
settings_rows = [r for r in rows if r[1] == settings_path]
if len(settings_rows) != 1 or settings_rows[0][0] != 'GET':
    sys.exit(f'wanted one settings-file GET, got {settings_rows}')
rows = [r for r in rows if r[1] != settings_path]
if len(rows) != 3:
    sys.exit(f'wanted 3 requests, got {rows}')
if any(not row[1].startswith('repos/partsfoundry/crate-workflows-test/labels') for row in rows):
    sys.exit(f'non-label request: {rows}')
gets = [r for r in rows if r[0] == 'GET' and
        r[1] == 'repos/partsfoundry/crate-workflows-test/labels?per_page=100']
if len(gets) != 1:
    sys.exit(f'wanted one label list GET, got {gets}')
patches = [r for r in rows if r[0] == 'PATCH']
if len(patches) != 1 or not patches[0][1].endswith('/labels/help%20wanted'):
    sys.exit(f'wanted one help wanted PATCH, got {patches}')
if json.loads(patches[0][3]) != {'color': '008672'}:
    sys.exit(f'the PATCH carries more than color: {patches[0]}')
posts = [r for r in rows if r[0] == 'POST']
if len(posts) != 1 or posts[0][1] != 'repos/partsfoundry/crate-workflows-test/labels':
    sys.exit(f'wanted one triaged POST, got {posts}')
body = json.loads(posts[0][3])
if body.get('name') != 'triaged' or body.get('color') != 'fbca04' or 'description' not in body:
    sys.exit(f'the POST does not name triaged with color and description: {body}')
PY
then
	echo "settings-main selftest: apply-settings labels-only: the request log does not match:" >&2
	cat "$work/log" >&2
	fail=1
fi

# (f) apply-settings --labels-only on the declined-labels settings makes no request except one read
# of the settings file.
: >"$work/log"
rc=0
out="$(STUB_DIR="$work" STUB_LOG="$work/log" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --settings "$work/declined-settings.json" \
	--labels-only 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings labels-only, declined labels: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if ! printf '%s\n' "$out" | grep -qxF 'apply-settings: nothing to apply; profile published-crate declines labels'; then
	echo "settings-main selftest: apply-settings labels-only, declined labels: no declined message:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if [ "$(wc -l <"$work/log")" -ne 1 ] ||
	! grep -q '^GET.*repos/partsfoundry/crate-workflows-test/contents/\.github/repository-settings.toml' "$work/log"; then
	echo "settings-main selftest: apply-settings labels-only, declined labels: wanted one settings-file GET alone:" >&2
	cat "$work/log" >&2
	fail=1
fi

# (h) a failed labels read refuses in both a real and a dry labels-only run, with no other request
# beside one read of the settings file.
for dry in "" "--dry-run"; do
	: >"$work/log"
	rc=0
	# shellcheck disable=SC2086 # dry is one optional word
	out="$(STUB_DIR="$work" STUB_LABELS_ERROR=1 STUB_LOG="$work/log" PATH="$work/bin:$PATH" \
		python3 script/apply-settings "$repo" --labels-only $dry 2>&1)" || rc=$?
	if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
		echo "settings-main selftest: apply-settings labels-only, failed read '$dry': exit $rc, wanted 1 and no crash:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
	if ! printf '%s\n' "$out" | grep -qF 'REFUSED at read existing labels'; then
		echo "settings-main selftest: apply-settings labels-only, failed read '$dry': no refusal line:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
	if [ "$(wc -l <"$work/log")" -ne 2 ] ||
		! grep -qF 'repos/partsfoundry/crate-workflows-test/contents/.github/repository-settings.toml' "$work/log" ||
		! grep -qF 'repos/partsfoundry/crate-workflows-test/labels?per_page=100' "$work/log"; then
		echo "settings-main selftest: apply-settings labels-only, failed read '$dry': wanted the settings-file GET and the labels GET alone:" >&2
		cat "$work/log" >&2
		fail=1
	fi
done

# The repository's own settings file end to end: script/check-settings and script/apply-settings
# read .github/repository-settings.toml, name the source they used, refuse an invalid or
# unreadable file, treat a repository with no file as unclassified, and check the profile against
# the root Cargo.toml.
printf '{"topics": [%s, "filesystem"], "description": "A stand-in description", "homepage": ""}\n' \
	"$shared" >"$work/live.json"
settings_file="$work/repository-settings.toml"
printf 'profile = "published-crate"\ntopics = ["filesystem"]\n' >"$settings_file"
settings_other="$work/repository-settings-other.toml"
printf 'profile = "published-crate"\ntopics = ["other"]\n' >"$settings_other"
settings_not_rust="$work/repository-settings-not-rust.toml"
printf 'profile = "not-rust"\ndescription = "A stand-in description"\n' >"$settings_not_rust"
settings_bad="$work/repository-settings-invalid.toml"
printf 'profile = 3\n' >"$settings_bad"

# 1. no file (HTTP 404): check-settings exits 2 as unclassified, apply-settings exits 1 as
# unclassified.
rc=0
out="$(STUB_DIR="$work" STUB_REPOSITORY_SETTINGS_MISSING=1 PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 2 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	! printf '%s\n' "$out" | grep -q 'unclassified'; then
	echo "settings-main selftest: check-settings, no settings file: exit $rc, wanted 2 and unclassified:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
rc=0
out="$(STUB_DIR="$work" STUB_REPOSITORY_SETTINGS_MISSING=1 PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/apply-settings "$repo" --dry-run \
	--cargo-toml "$work/cargo.toml" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	! printf '%s\n' "$out" | grep -q 'unclassified'; then
	echo "settings-main selftest: apply-settings, no settings file: exit $rc, wanted 1 and unclassified:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# 2. a repository settings file matching the repository is read and reports no metadata finding.
rc=0
out="$(STUB_DIR="$work" STUB_REPOSITORY_SETTINGS="$settings_file" PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, repository settings file: exit $rc, wanted 0 or 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if ! printf '%s\n' "$out" | grep -qxF 'settings source: .github/repository-settings.toml'; then
	echo "settings-main selftest: check-settings, repository settings file: no file source line:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for key in metadata.topics metadata.description metadata.homepage; do
	if printf '%s\n' "$out" | grep -q "$key"; then
		echo "settings-main selftest: check-settings, repository settings file: reported $key:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done

# 3. a failed settings-file read: check-settings exits 2, apply-settings exits 1, both naming the
# file and neither calling the repository unclassified.
rc=0
out="$(STUB_DIR="$work" STUB_REPOSITORY_SETTINGS_ERROR=1 PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 2 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	! printf '%s\n' "$out" | grep -q '.github/repository-settings.toml' ||
	printf '%s\n' "$out" | grep -q 'unclassified'; then
	echo "settings-main selftest: check-settings, unreadable file: exit $rc, wanted 2 naming the file:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
rc=0
out="$(STUB_DIR="$work" STUB_REPOSITORY_SETTINGS_ERROR=1 PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/apply-settings "$repo" --dry-run \
	--cargo-toml "$work/cargo.toml" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	! printf '%s\n' "$out" | grep -q '.github/repository-settings.toml' ||
	printf '%s\n' "$out" | grep -q 'unclassified'; then
	echo "settings-main selftest: apply-settings, unreadable file: exit $rc, wanted 1 naming the file:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# 4. --repository-settings reads a local file; a matching file applies, and a differing one applies
# its own topics with exit 0 (no disagreement).
rc=0
out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" \
	--repository-settings "$settings_file" 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	! printf '%s\n' "$out" | grep -qxF "settings source: .github/repository-settings.toml (local $settings_file)" ||
	! printf '%s\n' "$out" | grep -qxF "apply-settings: (dry run) topics will be ['rust', 'no-std', 'formal-verification', 'kani', 'filesystem']"; then
	echo "settings-main selftest: apply-settings, local repository settings file: exit $rc, wanted a clean dry run:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
rc=0
out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" \
	--repository-settings "$settings_other" 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	printf '%s\n' "$out" | grep -q 'differ' ||
	! printf '%s\n' "$out" | grep -qxF "settings source: .github/repository-settings.toml (local $settings_other)" ||
	! printf '%s\n' "$out" | grep -qxF "apply-settings: (dry run) topics will be ['rust', 'no-std', 'formal-verification', 'kani', 'other']"; then
	echo "settings-main selftest: apply-settings, differing local repository settings file: exit $rc, wanted a clean dry run with its own topics:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# 5. a not-rust profile with a root Cargo.toml is a finding.
rc=0
out="$(STUB_DIR="$work" STUB_REPOSITORY_SETTINGS="$settings_not_rust" PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	! printf '%s\n' "$out" | grep -q 'profile not-rust: the root'; then
	echo "settings-main selftest: check-settings, profile evidence: exit $rc, wanted 1 and the not-rust finding:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# 6. an invalid remote settings file exits 2, names the file and prints no traceback.
rc=0
out="$(STUB_DIR="$work" STUB_REPOSITORY_SETTINGS="$settings_bad" PYTHONPATH="$work/py" \
	PATH="$work/bin:$PATH" python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 2 ] || printf '%s\n' "$out" | grep -q 'Traceback' ||
	! printf '%s\n' "$out" | grep -q '.github/repository-settings.toml'; then
	echo "settings-main selftest: check-settings, invalid remote settings file: exit $rc, wanted 2 naming the file:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# Organization variables end to end. The stub serves STUB_ORG_VARIABLES and STUB_REPO_VARIABLES,
# refuses both when STUB_VARIABLES_ERROR is set, and answers {} to a ruleset POST.
org_vars="$work/org-variables.json"
repo_vars="$work/repo-variables.json"
python3 - "$org_vars" "$repo_vars" <<'PY'
import json, sys


def dump(path, pairs):
    with open(path, 'w') as f:
        json.dump({'total_count': len(pairs),
                   'variables': [{'name': n, 'value': v} for n, v in pairs]}, f)


dump(sys.argv[1], [
    ('CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS', 'other-reviewer'),
    ('CRATE_WORKFLOWS_CRATES_IO_OWNERS', 'calef'),
])
dump(sys.argv[2], [
    ('CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS', 'repo-reviewer'),
    ('CRATE_WORKFLOWS_CRATES_IO_OWNERS', 'calef'),
])
PY
printf '{"topics": [%s, "filesystem"], "description": "A stand-in description", "homepage": ""}\n' \
	"$shared" >"$work/live.json"

# 1. check-settings warns on each overlapping variable and lets the repository value win over the
# legacy settings.
rc=0
out="$(STUB_DIR="$work" STUB_ORG_VARIABLES="$org_vars" STUB_REPO_VARIABLES="$repo_vars" \
	PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/check-settings "$repo" 2>&1)" || rc=$?
if { [ "$rc" != 0 ] && [ "$rc" != 1 ]; } || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, variable overrides: exit $rc, wanted 0 or 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for variable in CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS CRATE_WORKFLOWS_CRATES_IO_OWNERS; do
	want="::warning::check-settings: repository variable $variable on partsfoundry/crate-workflows-test overrides the organization variable; the repository value wins (see https://github.com/partsfoundry/crate-workflows/blob/main/docs/organization-variables.md)"
	got="$(printf '%s\n' "$out" | grep -cxF "$want" || true)"
	if [ "$got" != 1 ]; then
		echo "settings-main selftest: check-settings, variable overrides: wanted one warning for $variable, got $got:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done
if ! printf '%s\n' "$out" | grep -qxF "  - environment reviewers: file says ['repo-reviewer'], repository has []" ||
	printf '%s\n' "$out" | grep -qF "environment reviewers: file says ['calef']"; then
	echo "settings-main selftest: check-settings, variable overrides: the environment finding does not name the repository value:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# 2. apply-settings uses --org-variable values in a dry run and sends them in a real run.
opt_args="--org-variable CRATE_WORKFLOWS_MAINTAINER_TEAM=opt-team --org-variable CRATE_WORKFLOWS_APP_SLUG=opt-smelter --org-variable CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID=777 --org-variable CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS=opt-reviewer"
rc=0
# shellcheck disable=SC2086 # opt_args is four fixed option pairs
out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" $opt_args 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings, --org-variable dry run: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for wanted in opt-team opt-smelter opt-reviewer; do
	if ! printf '%s\n' "$out" | grep -qF "$wanted"; then
		echo "settings-main selftest: apply-settings, --org-variable dry run: output does not name $wanted:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done
for legacy in crate-maintainers partsfoundry-smelter calef; do
	if printf '%s\n' "$out" | grep -qF "$legacy"; then
		echo "settings-main selftest: apply-settings, --org-variable dry run: output names the legacy value $legacy:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done

: >"$work/log"
rc=0
# shellcheck disable=SC2086 # opt_args is four fixed option pairs
out="$(STUB_DIR="$work" STUB_LOG="$work/log" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --cargo-toml "$work/cargo.toml" $opt_args 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings, --org-variable real run: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
if ! python3 - "$work/log" <<'PY'
import json, sys

rows = []
with open(sys.argv[1]) as f:
    for line in f:
        line = line.rstrip('\n')
        parts = line.split('\t')
        if len(parts) < 4:
            sys.exit(f'bad log line: {line!r}')
        rows.append((parts[0], parts[1], parts[2], '\t'.join(parts[3:])))
ruleset_posts = [r for r in rows
                 if r[0] == 'POST' and r[1] == 'repos/partsfoundry/crate-workflows-test/rulesets']
if not any(any(actor.get('actor_id') == 777
               for actor in json.loads(r[3]).get('bypass_actors', []))
           for r in ruleset_posts):
    sys.exit(f'no tag ruleset POST carries actor 777: {ruleset_posts}')
team_puts = [r for r in rows
             if r[0] == 'PUT' and
             r[1] == 'orgs/partsfoundry/teams/opt-team/repos/partsfoundry/crate-workflows-test']
if len(team_puts) != 1 or json.loads(team_puts[0][3]) != {'permission': 'maintain'}:
    sys.exit(f'wanted one team PUT with maintain, got {team_puts}')
app_puts = [r for r in rows
            if r[0] == 'PUT' and r[1] == 'repos/partsfoundry/crate-workflows-test/installation']
if len(app_puts) != 1 or json.loads(app_puts[0][3]) != {'permission': 'write'}:
    sys.exit(f'wanted one app PUT with write, got {app_puts}')
PY
then
	echo "settings-main selftest: apply-settings, --org-variable real run: the request log does not match:" >&2
	cat "$work/log" >&2
	fail=1
fi

# --org-variable errors: an unknown name or missing = exits 2 in both scripts; a malformed value
# fails naming the variable, organization and documentation page.
for script in apply-settings check-settings; do
	for option in "CRATE_WORKFLOWS_NOPE=x" "CRATE_WORKFLOWS_APP_SLUG"; do
		rc=0
		out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
			python3 script/$script "$repo" --org-variable "$option" 2>&1)" || rc=$?
		if [ "$rc" != 2 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
			echo "settings-main selftest: $script, bad --org-variable '$option': exit $rc, wanted 2:" >&2
			printf '%s\n' "$out" >&2
			fail=1
		fi
		if ! printf '%s\n' "$out" | grep -qF "partsfoundry" ||
			! printf '%s\n' "$out" | grep -qF "https://github.com/partsfoundry/crate-workflows/blob/main/docs/organization-variables.md"; then
			echo "settings-main selftest: $script, bad --org-variable '$option': output names no organization or page:" >&2
			printf '%s\n' "$out" >&2
			fail=1
		fi
	done
done
for bad in "CRATE_WORKFLOWS_APP_SLUG=" "CRATE_WORKFLOWS_TAG_BYPASS_ACTOR_ID=0" \
	"CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS=calef,calef" \
	"CRATE_WORKFLOWS_ENVIRONMENT_REVIEWERS=bad-"; do
	variable="${bad%%=*}"
	for pair in "apply-settings:1" "check-settings:2"; do
		script="${pair%%:*}"
		want_rc="${pair##*:}"
		rc=0
		out="$(STUB_DIR="$work" PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
			python3 script/$script "$repo" --org-variable "$bad" 2>&1)" || rc=$?
		if [ "$rc" != "$want_rc" ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
			echo "settings-main selftest: $script, malformed --org-variable '$bad': exit $rc, wanted $want_rc:" >&2
			printf '%s\n' "$out" >&2
			fail=1
		fi
		for needle in "$variable" "partsfoundry" "https://github.com/partsfoundry/crate-workflows/blob/main/docs/organization-variables.md"; do
			if ! printf '%s\n' "$out" | grep -qF "$needle"; then
				echo "settings-main selftest: $script, malformed --org-variable '$bad': output does not name $needle:" >&2
				printf '%s\n' "$out" >&2
				fail=1
			fi
		done
	done
done

# 3. --labels-only resolves no variables, even when the variable read is refused.
for pair in "--dry-run:$work/labels-right.json" ":$work/labels-apply.json"; do
	dry="${pair%%:*}"
	labels="${pair##*:}"
	: >"$work/log"
	rc=0
	# shellcheck disable=SC2086 # dry is one optional word
	out="$(STUB_DIR="$work" STUB_VARIABLES_ERROR=1 STUB_LOG="$work/log" STUB_LABELS="$labels" \
		PATH="$work/bin:$PATH" python3 script/apply-settings "$repo" --labels-only $dry 2>&1)" || rc=$?
	if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
		echo "settings-main selftest: apply-settings labels-only, variables refused '$dry': exit $rc, wanted 0 and no crash:" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
	if grep -qF 'actions/organization-variables' "$work/log" ||
		grep -qF 'actions/variables' "$work/log"; then
		echo "settings-main selftest: apply-settings labels-only, variables refused '$dry': made a variables request:" >&2
		cat "$work/log" >&2
		fail=1
	fi
done

# 4. A refused variable read in check-settings is a finding and the legacy facts still resolve; in
# apply-settings it is one notice and the run still plans the topics.
rc=0
out="$(STUB_DIR="$work" STUB_VARIABLES_ERROR=1 PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/check-settings "$repo" 2>&1)" || rc=$?
if [ "$rc" != 1 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, variables refused: exit $rc, wanted 1 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for needle in 'variables unreadable on partsfoundry/crate-workflows-test:' \
	'SETTINGS_TOKEN needs the repository Variables: read permission to read the organization facts and report repository overrides' \
	"environment reviewers: file says ['calef'], repository has []"; do
	if ! printf '%s\n' "$out" | grep -qF "$needle"; then
		echo "settings-main selftest: check-settings, variables refused: output does not carry '$needle':" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done

rc=0
out="$(STUB_DIR="$work" STUB_VARIABLES_ERROR=1 PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/apply-settings "$repo" --dry-run --cargo-toml "$work/cargo.toml" 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: apply-settings, variables refused: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
got="$(printf '%s\n' "$out" | grep -c '^::notice::apply-settings: variables unreadable:' || true)"
if [ "$got" != 1 ] || ! printf '%s\n' "$out" | grep -qF 'topics will be'; then
	echo "settings-main selftest: apply-settings, variables refused: wanted one notice line and the topics plan:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi

# 5. A refused read with no legacy fallback for the organization exits 2 naming both the read and
# the missing variable.
copy="$work/example-settings.json"
python3 - "settings/repository-settings.json" "$copy" <<'PY'
import json, sys

settings = json.load(open(sys.argv[1]))
settings['template']['organization'] = 'example'
settings['template']['repositories_elsewhere'] = []
settings['owners'] = {}
with open(sys.argv[2], 'w') as f:
    json.dump(settings, f)
PY
rc=0
out="$(STUB_DIR="$work" STUB_VARIABLES_ERROR=1 PYTHONPATH="$work/py" PATH="$work/bin:$PATH" \
	python3 script/check-settings "$repo" --settings "$copy" 2>&1)" || rc=$?
if [ "$rc" != 2 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: check-settings, variables refused with no legacy: exit $rc, wanted 2 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for needle in 'variables unreadable on partsfoundry/crate-workflows-test:' \
	'CRATE_WORKFLOWS_MAINTAINER_TEAM is not set for organization partsfoundry'; do
	if ! printf '%s\n' "$out" | grep -qF "$needle"; then
		echo "settings-main selftest: check-settings, variables refused with no legacy: output does not carry '$needle':" >&2
		printf '%s\n' "$out" >&2
		fail=1
	fi
done

# (i) script/sync-labels sends each required label with its palette color.
: >"$work/log"
rc=0
out="$(PATH="$work/bin:$PATH" STUB_LOG="$work/log" sh script/sync-labels "$repo" 2>&1)" || rc=$?
if [ "$rc" != 0 ] || printf '%s\n' "$out" | grep -q 'Traceback'; then
	echo "settings-main selftest: sync-labels: exit $rc, wanted 0 and no crash:" >&2
	printf '%s\n' "$out" >&2
	fail=1
fi
for pair in needs-architect:b60205 architect-ruled:0e8a16 held-by-lane:ffaa77 \
	dependency-review:ff00ff triaged:fbca04 blocked:554400; do
	name="${pair%%:*}"
	color="${pair##*:}"
	if ! grep -F "new_name=$name" "$work/log" | grep -qF "color=$color"; then
		echo "settings-main selftest: sync-labels: no request names $name with color=$color:" >&2
		cat "$work/log" >&2
		fail=1
	fi
done

[ "$fail" = 0 ] || exit 1
echo "settings-main selftest: ok"
