#!/bin/sh
# shellcheck shell=sh
#
# helpers/changelog-pull-request-selftest.sh: prove helpers/changelog-pull-request.sh's refold guard
# and its cut from main, against a stand-in `gh` and a local bare repository: no network.
#
#     sh helpers/changelog-pull-request-selftest.sh
#
# Every case prints `changelog-pull-request selftest: <case>: exit <rc>, output: <out>` to standard
# error when it fails; all passing prints `changelog-pull-request selftest: ok`.

set -eu

cd "$(dirname "$0")/.."
helper="$PWD/helpers/changelog-pull-request.sh"
fail=0

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# The stand-in gh answers each request from a file under $FAKE_GH_DIR, named by the request with
# every character outside [A-Za-z0-9._-] replaced by `_`.
stub="$work/gh"
cat >"$stub" <<'STUB'
#!/bin/sh
set -eu
dir="$FAKE_GH_DIR"
encode() { printf '%s' "$1" | tr -c 'A-Za-z0-9._-' '_'; }
answer_path() { printf '%s/%s' "$dir" "$(encode "$1")"; }
all="$*"
sub="$1"
shift
case "$sub" in
api)
	path="$1"
	shift
	file="$(answer_path "$path")"
	[ -f "$file" ] || exit 1
	filter=''
	while [ "$#" -gt 0 ]; do
		case "$1" in
		--jq)
			filter="$2"
			shift 2
			;;
		*) shift ;;
		esac
	done
	if [ -n "$filter" ]; then
		jq -r "$filter" "$file"
	else
		cat "$file"
	fi
	;;
pr)
	action="$1"
	shift
	case "$action" in
	list)
		head=''
		filter=''
		while [ "$#" -gt 0 ]; do
			case "$1" in
			--head)
				head="$2"
				shift 2
				;;
			--jq)
				filter="$2"
				shift 2
				;;
			*) shift ;;
			esac
		done
		if [ -n "$head" ]; then
			file="$(answer_path "pr-list-head-$head")"
		else
			file="$(answer_path 'pr-list-base')"
		fi
		if [ -f "$file" ]; then
			jq -r "$filter" "$file"
		else
			printf '[]' | jq -r "$filter"
		fi
		;;
	create | close | edit) printf 'pr %s %s\n' "$action" "$*" >>"$dir/calls" ;;
	*)
		echo "stand-in gh: unexpected $all" >&2
		exit 1
		;;
	esac
	;;
*)
	echo "stand-in gh: unexpected $all" >&2
	exit 1
	;;
esac
STUB
chmod +x "$stub"

encode() { printf '%s' "$1" | tr -c 'A-Za-z0-9._-' '_'; }
answer_dir=''
new_answers() { answer_dir="$(mktemp -d "$work/answers.XXXXXX")"; }
answer() { printf '%s' "$2" >"$answer_dir/$(encode "$1")"; }
answer_file() { cp "$2" "$answer_dir/$(encode "$1")"; }

# fails <case>: the last run's exit code and output did not match.
fails() {
	printf 'changelog-pull-request selftest: %s: exit %s, output: %s\n' "$1" "${rc:-}" "${out:-}" >&2
	fail=1
}

# check <case> <want exit> <want output>: compares the last run.
check() {
	if [ "${rc:-}" != "$2" ] || [ "${out:-}" != "$3" ]; then
		fails "$1"
	fi
}

# refold <case> <want exit> <want output> <tag>
refold_run() {
	label="$1"
	set +e
	out="$(CHANGELOG_PULL_REQUEST_GH="$stub" FAKE_GH_DIR="$answer_dir" GITHUB_REPOSITORY=o/r \
		sh "$helper" refold-check "$4" 2>/dev/null)"
	rc=$?
	set -e
	check "$label" "$2" "$3"
}

latest_v24='{"tag_name":"v24"}'
pulls_v24='repos/o/r/pulls?state=open&head=o:changelog-v24'

new_answers
answer repos/o/r/releases/latest "$latest_v24"
answer "$pulls_v24" '[{"number":238,"user":{"login":"partsfoundry-smelter[bot]"}}]'
refold_run "our app's pull request" 0 'refold 238' v24

new_answers
answer repos/o/r/releases/latest "$latest_v24"
answer "$pulls_v24" '[{"number":238,"user":{"login":"nife-smelter[bot]"}}]'
refold_run "the other app" 0 'refold 238' v24

new_answers
answer repos/o/r/releases/latest "$latest_v24"
answer "$pulls_v24" '[{"number":238,"user":{"login":"someone"}}]'
refold_run "a person's pull request" 0 \
	'skip: #238 from changelog-v24 was opened by someone, not by one of our apps' v24

new_answers
answer repos/o/r/releases/latest "$latest_v24"
answer "$pulls_v24" '[{"number":238,"user":{"login":"partsfoundry-smelter[bot]"}},{"number":239,"user":{"login":"someone"}}]'
refold_run 'two pull requests, the first ours' 0 'refold 238' v24

new_answers
answer repos/o/r/releases/latest "$latest_v24"
answer "$pulls_v24" '[{"number":239,"user":{"login":"someone"}},{"number":238,"user":{"login":"partsfoundry-smelter[bot]"}}]'
refold_run "two pull requests, the first a person's" 0 \
	'skip: #239 from changelog-v24 was opened by someone, not by one of our apps' v24

new_answers
answer repos/o/r/releases/latest "$latest_v24"
answer "$pulls_v24" '[]'
refold_run 'no pull request' 0 'skip: no open pull request from changelog-v24' v24

new_answers
answer repos/o/r/releases/latest '{"tag_name":"v25"}'
refold_run 'not the newest release' 0 \
	'skip: v24 is not the newest release (v25); the fold for v25 replaced its pull request' v24

new_answers
refold_run 'the newest release unreadable' 1 '' v24

new_answers
answer repos/o/r/releases/latest "$latest_v24"
refold_run 'the pull requests unreadable' 1 '' v24

for bad in v0 v024 24 v24x ''; do
	new_answers
	refold_run "the tag '$bad'" 2 '' "$bad"
done

new_answers
set +e
out="$(CHANGELOG_PULL_REQUEST_GH="$stub" FAKE_GH_DIR="$answer_dir" GITHUB_REPOSITORY=o/r \
	sh "$helper" 2>/dev/null)"
rc=$?
set -e
check 'no subcommand' 2 ''

new_answers
set +e
out="$(CHANGELOG_PULL_REQUEST_GH="$stub" FAKE_GH_DIR="$answer_dir" GITHUB_REPOSITORY=o/r \
	sh "$helper" refold-check 2>/dev/null)"
rc=$?
set -e
check 'refold-check with no tag' 2 ''

# A real repository: a bare origin, and a seed clone that commits the scheduled and the released
# CHANGELOG.md and pushes it as main.
origin="$work/origin.git"
seed="$work/seed"
git init -q --bare "$origin"
git clone -q "$origin" "$seed" 2>/dev/null
git -C "$seed" checkout -q -b main
git -C "$seed" config user.name changelog-pull-request-selftest
git -C "$seed" config user.email selftest@example.invalid
cat >"$seed/CHANGELOG.md" <<'EOF'
# Changelog

## Unreleased

- A.
- B.

## v23 (2026-12-07)

- Old entry.
EOF
git -C "$seed" add CHANGELOG.md
git -C "$seed" commit -q -m 'seed'
# The release tag is what `open` reads the released tree from, `changelog.d/` included, so the
# fixture carries one, as every release does. It stays where it is when main moves.
git -C "$seed" tag v24
git -C "$seed" push -q origin main
git -C "$seed" push -q origin refs/tags/v24
released="$work/released.md"
cp "$seed/CHANGELOG.md" "$released"

open_answers() {
	new_answers
	answer repos/o/r/releases/latest "$latest_v24"
	answer repos/o/r/releases/tags/v24 '{"published_at":"2026-12-14T03:00:00Z"}'
	answer_file 'repos/o/r/contents/CHANGELOG.md?ref=v24' "$released"
	answer "$pulls_v24" '[]'
}

# The repository `open` runs against. A case that needs a different tree at the tag publishes its
# own fixture and moves this, so the fragment cases do not disturb the sequence above.
open_origin="$origin"

# open_clone: a fresh clone of open_origin, at whatever main is now.
open_clone() {
	dir="$(mktemp -d "$work/clone.XXXXXX")"
	git clone -q "file://$open_origin" "$dir"
	git -C "$dir" config user.name changelog-pull-request-selftest
	git -C "$dir" config user.email selftest@example.invalid
	printf '%s' "$dir"
}

# open_run <case> <want exit> [<clone>]: runs `open v24` in the clone (a fresh one when none is
# given), leaving rc, out and the answers.
open_run() {
	label="$1"
	clone="${3:-}"
	[ -n "$clone" ] || clone="$(open_clone)"
	set +e
	out="$(cd "$clone" && CHANGELOG_PULL_REQUEST_GH="$stub" FAKE_GH_DIR="$answer_dir" \
		GITHUB_REPOSITORY=o/r CHANGELOG_PULL_REQUEST_PUSH_URL="file://$open_origin" \
		sh "$helper" open v24 2>/dev/null)"
	rc=$?
	set -e
	if [ "${rc:-}" != "$2" ]; then
		fails "$label"
	fi
}

# The pulls path answers `[]`, so `.[0].number // empty` prints nothing: the helper must read that
# as no open pull request and create one.
open_answers
open_run 'open: the first open' 0
if [ "$(grep -c '^pr create ' "$answer_dir/calls" 2>/dev/null || true)" != 1 ] ||
	! grep -q '^pr create .*--head changelog-v24' "$answer_dir/calls" 2>/dev/null; then
	fails 'open: the first open'
fi
if [ "$(git -C "$origin" rev-parse changelog-v24^)" != "$(git -C "$origin" rev-parse main)" ]; then
	fails 'open: the first open'
fi
if [ "$(git -C "$origin" log -1 --format=%an changelog-v24)" != 'nife-smelter[bot]' ]; then
	fails 'open: the first open'
fi
want='# Changelog

## Unreleased

Nothing yet.

## v24 (2026-12-14)

- A.
- B.

## v23 (2026-12-07)

- Old entry.'
if [ "$(git -C "$origin" show changelog-v24:CHANGELOG.md)" != "$want" ]; then
	fails 'open: the first open'
fi

# A tag whose tree carries no changelog.d at all: the fold is the one before the fragment step, and
# the commit it cuts holds no directory.
open_answers
open_run 'open: a tag with no changelog.d at all' 0
if git -C "$origin" cat-file -e changelog-v24:changelog.d 2>/dev/null; then
	fails 'open: a tag with no changelog.d at all'
fi
if [ "$(git -C "$origin" show changelog-v24:CHANGELOG.md)" != "$want" ]; then
	fails 'open: a tag with no changelog.d at all'
fi

# The clone is made before main moves, so that the helper must fetch the new main: an `open` that
# starts from the clone's branch would cut a stale fold (falsification F7).
clone="$(open_clone)"
cat >"$seed/CHANGELOG.md" <<'EOF'
# Changelog

## Unreleased

- A.
- B.
- C.

## v23 (2026-12-07)

- Old entry.
EOF
git -C "$seed" add CHANGELOG.md
git -C "$seed" commit -q -m 'C after the release'
git -C "$seed" push -q origin main
moved="$(git -C "$origin" rev-parse main)"

open_answers
answer "$pulls_v24" '[{"number":238}]'
open_run 'open: cut again after main moved' 0 "$clone"
if [ "$(printf '%s\n' "$out" | tail -n 1)" != 'updated pull request 238: cut again from main' ]; then
	fails 'open: cut again after main moved'
fi
if grep -q '^pr create ' "$answer_dir/calls" 2>/dev/null; then
	fails 'open: cut again after main moved'
fi
if [ "$(git -C "$origin" rev-parse changelog-v24^)" != "$moved" ]; then
	fails 'open: cut again after main moved'
fi
want='# Changelog

## Unreleased

- C.

## v24 (2026-12-14)

- A.
- B.

## v23 (2026-12-07)

- Old entry.'
if [ "$(git -C "$origin" show changelog-v24:CHANGELOG.md)" != "$want" ]; then
	fails 'open: cut again after main moved'
fi

open_answers
answer pr-list-base '[{"number":230,"headRefName":"changelog-v23","isCrossRepository":false},{"number":238,"headRefName":"changelog-v24","isCrossRepository":false},{"number":240,"headRefName":"changelog-v25","isCrossRepository":false},{"number":231,"headRefName":"changelog-v22","isCrossRepository":true},{"number":241,"headRefName":"changelog-vnext","isCrossRepository":false}]'
open_run 'open: older folds are closed, newer ones and forks kept' 0
if ! grep -q '^pr close 230 ' "$answer_dir/calls" 2>/dev/null; then
	fails 'open: older folds are closed, newer ones and forks kept'
fi
for kept in 231 238 240 241; do
	if grep -q "^pr close $kept " "$answer_dir/calls" 2>/dev/null; then
		fails 'open: older folds are closed, newer ones and forks kept'
	fi
done

# The pulls query is scoped to `o:changelog-v24`; `gh pr list --head` would also answer with the
# fork's 999 and stop the fold from being opened.
open_answers
answer pr-list-head-changelog-v24 '[{"number":999}]'
open_run "open: a fork's pull request from a branch of the same name" 0
if [ "$(grep -c '^pr create ' "$answer_dir/calls" 2>/dev/null || true)" != 1 ] ||
	! grep -q '^pr create .*--head changelog-v24' "$answer_dir/calls" 2>/dev/null; then
	fails "open: a fork's pull request from a branch of the same name"
fi

before="$(git -C "$origin" rev-parse changelog-v24)"
cat >"$work/nothing.md" <<'EOF'
# Changelog

## Unreleased

Nothing yet.

## v23 (2026-12-07)

- Old entry.
EOF
open_answers
answer_file 'repos/o/r/contents/CHANGELOG.md?ref=v24' "$work/nothing.md"
open_run 'open: nothing under Unreleased shipped' 0
case "$out" in
"nothing under Unreleased shipped in v24"*) ;;
*) fails 'open: nothing under Unreleased shipped' ;;
esac
if [ "$(git -C "$origin" rev-parse changelog-v24)" != "$before" ] ||
	[ -f "$answer_dir/calls" ]; then
	fails 'open: nothing under Unreleased shipped'
fi

# No pulls answer: the pulls read fails, so the helper must exit 1 and create nothing.
open_answers
rm "$answer_dir/$(encode "$pulls_v24")"
open_run 'open: the open pull requests unreadable' 1
if grep -q '^pr create ' "$answer_dir/calls" 2>/dev/null; then
	fails 'open: the open pull requests unreadable'
fi

before="$(git -C "$origin" rev-parse changelog-v24)"
open_answers
answer repos/o/r/releases/latest '{"tag_name":"v25"}'
open_run 'open: not the newest release' 0
if [ "$out" != 'skip: v24 is not the newest release (v25); the fold for v25 replaced its pull request' ] ||
	[ "$(git -C "$origin" rev-parse changelog-v24)" != "$before" ] ||
	[ -f "$answer_dir/calls" ]; then
	fails 'open: not the newest release'
fi

before="$(git -C "$origin" rev-parse changelog-v24)"
open_answers
answer repos/o/r/releases/tags/v24 '{"published_at":null}'
open_run 'open: no publication date' 1
if [ "$(git -C "$origin" rev-parse changelog-v24)" != "$before" ]; then
	fails 'open: no publication date'
fi

before="$(git -C "$origin" rev-parse changelog-v24)"
open_answers
rm "$answer_dir/$(encode 'repos/o/r/contents/CHANGELOG.md?ref=v24')"
open_run 'open: the released changelog unreadable' 1
if [ "$(git -C "$origin" rev-parse changelog-v24)" != "$before" ]; then
	fails 'open: the released changelog unreadable'
fi

# fixture <name>: a bare origin and a seed clone of its own, named by the globals `fixture_origin`
# and `fixture_seed`, so a case can put its own tree at the tag without disturbing the sequence
# above.
fixture() {
	fixture_origin="$work/$1.git"
	fixture_seed="$work/$1"
	git init -q --bare "$fixture_origin"
	git clone -q "$fixture_origin" "$fixture_seed" 2>/dev/null
	git -C "$fixture_seed" checkout -q -b main
	git -C "$fixture_seed" config user.name changelog-pull-request-selftest
	git -C "$fixture_seed" config user.email selftest@example.invalid
}

# publish <tag>: commits the seed's tree, tags it, and pushes main and the tag.
publish() {
	git -C "$fixture_seed" add -A
	git -C "$fixture_seed" commit -q -m "the tree at $1"
	git -C "$fixture_seed" tag "$1"
	git -C "$fixture_seed" push -q origin main
	git -C "$fixture_seed" push -q origin "refs/tags/$1"
}

# A tag whose tree carries two fragments: both are released in the section order, from the text the
# tag holds, and both files are deleted from the branch the fold cuts while main keeps them.
fixture fragments
cat >"$fixture_seed/CHANGELOG.md" <<'EOF'
# Changelog

## Unreleased

Nothing yet.

## v23 (2026-12-07)

- Old entry.
EOF
mkdir -p "$fixture_seed/changelog.d"
printf '%s\n' '- The starved pool entry.' >"$fixture_seed/changelog.d/271-starved-pool.md"
printf '%s\n' '- The queue entry.' >"$fixture_seed/changelog.d/297-queue-armed.md"
publish v24
released="$fixture_seed/CHANGELOG.md"
open_origin="$fixture_origin"
open_answers
open_run 'open: a tag whose tree carries two fragments' 0
want='# Changelog

## Unreleased

Nothing yet.

## v24 (2026-12-14)

- The queue entry.

- The starved pool entry.

## v23 (2026-12-07)

- Old entry.'
if [ "$(git -C "$fixture_origin" show changelog-v24:CHANGELOG.md)" != "$want" ]; then
	fails 'open: a tag whose tree carries two fragments'
fi
if [ -n "$(git -C "$fixture_origin" ls-tree -r --name-only changelog-v24 -- changelog.d)" ]; then
	fails 'open: a tag whose tree carries two fragments'
fi
for name in 271-starved-pool.md 297-queue-armed.md; do
	if ! git -C "$fixture_origin" cat-file -e "main:changelog.d/$name" 2>/dev/null; then
		fails 'open: a tag whose tree carries two fragments'
	fi
done

# A tag whose changelog.d holds no fragment, only the directory's own file: the fold is the one
# without the step and the manual is still there on the branch.
fixture empty
cat >"$fixture_seed/CHANGELOG.md" <<'EOF'
# Changelog

## Unreleased

- A.
- B.

## v23 (2026-12-07)

- Old entry.
EOF
mkdir -p "$fixture_seed/changelog.d"
printf '%s\n' '# The directory manual.' >"$fixture_seed/changelog.d/README.md"
publish v24
released="$fixture_seed/CHANGELOG.md"
open_origin="$fixture_origin"
open_answers
open_run 'open: a tag whose changelog.d holds no fragment' 0
want='# Changelog

## Unreleased

Nothing yet.

## v24 (2026-12-14)

- A.
- B.

## v23 (2026-12-07)

- Old entry.'
if [ "$(git -C "$fixture_origin" show changelog-v24:CHANGELOG.md)" != "$want" ]; then
	fails 'open: a tag whose changelog.d holds no fragment'
fi
if [ "$(git -C "$fixture_origin" show changelog-v24:changelog.d/README.md)" != \
	'# The directory manual.' ]; then
	fails 'open: a tag whose changelog.d holds no fragment'
fi

[ "$fail" = 0 ] && echo "changelog-pull-request selftest: ok"
exit "$fail"
