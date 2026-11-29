#!/usr/bin/env bash
# Runs ON THE SERVER (piped over SSH by .github/workflows/ci-cd.yml).
#
# Required env:  BENCH_PATH  (e.g. /home/skydot/test2)
#                SITE_NAME   (e.g. test2.localhost)
# Optional env:  APP_NAME        (default: restaurant_pos)
#                BRANCH          (default: main)
#                RUN_BENCH_STEPS (default: 0 = only sync code; 1 = also migrate,
#                                 build, clear cache and restart)
#                RESTART_CMD     (default: "bench restart"; "none" to skip)
#
# Everything lives inside main() so bash has read the whole script before any
# command runs (the script arrives on stdin, which a command could otherwise eat).
set -euo pipefail

main() {
	local app_name="${APP_NAME:-restaurant_pos}"
	local branch="${BRANCH:-main}"
	local restart_cmd="${RESTART_CMD:-bench restart}"

	# bench / node / yarn are often only on the login PATH; non-interactive SSH needs this.
	export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"
	if [ -s "$HOME/.nvm/nvm.sh" ]; then
		# shellcheck disable=SC1091
		. "$HOME/.nvm/nvm.sh" >/dev/null 2>&1 || true
	fi

	: "${BENCH_PATH:?BENCH_PATH is not set}"
	: "${SITE_NAME:?SITE_NAME is not set}"

	local app_dir="$BENCH_PATH/apps/$app_name"
	echo "==> Deploying $app_name ($branch) to site $SITE_NAME in $BENCH_PATH"
	cd "$app_dir"

	# Never silently throw away work done directly on the server.
	if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
		echo "ERROR: $app_dir has uncommitted changes on the server:" >&2
		git status --short >&2
		echo "Commit and push them from the server, or discard them, then re-run the deploy." >&2
		exit 1
	fi

	local previous current
	previous="$(git rev-parse HEAD)"
	git fetch origin "$branch"
	git checkout -q "$branch"
	git merge --ff-only "origin/$branch"
	current="$(git rev-parse HEAD)"
	echo "==> $previous -> $current"
	git --no-pager log --oneline "$previous..$current" || true

	if [ "${RUN_BENCH_STEPS:-0}" != "1" ]; then
		echo "==> Code synced to $current."
		echo "    Run migrate / build / restart on the server yourself"
		echo "    (or set the RUN_BENCH_STEPS=1 repo variable to automate them)."
		return 0
	fi

	cd "$BENCH_PATH"

	if ! git -C "$app_dir" diff --quiet "$previous" "$current" -- pyproject.toml; then
		echo "==> pyproject.toml changed, reinstalling app"
		./env/bin/pip install -q -e "apps/$app_name" </dev/null
	fi

	echo "==> bench migrate"
	bench --site "$SITE_NAME" migrate </dev/null

	echo "==> bench build"
	bench build --app "$app_name" </dev/null

	echo "==> clear cache"
	bench --site "$SITE_NAME" clear-cache </dev/null
	bench --site "$SITE_NAME" clear-website-cache </dev/null

	if [ "$restart_cmd" != "none" ]; then
		echo "==> $restart_cmd"
		eval "$restart_cmd" </dev/null
	fi

	echo "==> Deploy finished: $current"
}

main "$@"
