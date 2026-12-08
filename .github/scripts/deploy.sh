#!/usr/bin/env bash
# Runs ON THE SERVER (piped over SSH by .github/workflows/ci-cd.yml).
#
# Required env:  BENCH_PATH  (e.g. /home/skydot/test2)
#                SITE_NAME   (e.g. test2.localhost)
# Optional env:  APP_NAME        (default: restaurant_pos)
#                BRANCH          (default: main)
#                RUN_BENCH_STEPS (default: 0 = only sync code; 1 = also migrate,
#                                 build, clear cache and restart)
#                RESTART_CMD     (default: "none" = restart nothing. NEVER put a bench-wide
#                                 restart here: this bench runs more than this app. Set it to the
#                                 command that reloads only RMS, e.g.
#                                 "sudo supervisorctl restart <bench>-web:")
#
# Everything lives inside main() so bash has read the whole script before any
# command runs (the script arrives on stdin, which a command could otherwise eat).
set -euo pipefail

# ssh refuses a private key other users can read ("Permissions 0605 ... are too open", then
# "Permission denied (publickey)") and the fetch below fails. The keys belong to this user, so put
# any that have drifted back to 0600 rather than failing the deploy on a file mode. Only files whose
# first line is a PEM private-key header are touched; known_hosts, config and *.pub are left alone.
harden_ssh_keys() {
	local f repaired=0
	[ -d "$HOME/.ssh" ] || return 0
	chmod go-rwx "$HOME/.ssh" 2>/dev/null || true
	for f in "$HOME"/.ssh/*; do
		[ -f "$f" ] || continue
		case "${f##*/}" in *.pub | known_hosts | known_hosts.old | config | authorized_keys | environment) continue ;; esac
		head -n 1 "$f" 2>/dev/null | grep -q -- "-----BEGIN .*PRIVATE KEY-----" || continue
		[ -n "$(find "$f" -perm /077 -print -quit 2>/dev/null)" ] || continue
		chmod 600 "$f" 2>/dev/null || continue
		echo "==> Tightened permissions on $f (it was readable by other users; ssh would have ignored it)"
		repaired=1
	done
	if [ "$repaired" = 1 ]; then
		echo "    Check how that happened on the server: a deploy key should stay 0600."
	fi
	return 0
}

main() {
	local app_name="${APP_NAME:-restaurant_pos}"
	local branch="${BRANCH:-main}"
	# Default to restarting nothing. A bench-wide "bench restart" would bounce every site and worker
	# on this bench, not just RMS, so it is never the default: the deploy says what still has to be done.
	local restart_cmd="${RESTART_CMD:-none}"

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
	harden_ssh_keys
	if ! git fetch origin "$branch"; then
		echo "ERROR: the server could not fetch $branch from the remote." >&2
		echo "       If ssh reported a bad key, check the deploy key's owner and mode (it must be 0600)" >&2
		echo "       and that it is still authorised on the repository." >&2
		exit 1
	fi
	git checkout -q "$branch"
	git merge --ff-only "origin/$branch"
	current="$(git rev-parse HEAD)"
	echo "==> $previous -> $current"
	git --no-pager log --oneline "$previous..$current" || true

	if [ "${RUN_BENCH_STEPS:-0}" != "1" ]; then
		echo "==> Code synced to $current."
		echo "    Run migrate / build / reload RMS on the server yourself"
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

	if [ "$restart_cmd" = "none" ]; then
		echo "==> No restart configured (RESTART_CMD). Reload RMS yourself so the new Python is picked up."
	else
		echo "==> $restart_cmd"
		eval "$restart_cmd" </dev/null
	fi

	echo "==> Deploy finished: $current"
}

main "$@"
