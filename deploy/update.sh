#!/usr/bin/env bash
# Run as the unprivileged Docker user on the GameDeck VPS.
set -Eeuo pipefail
umask 077
root="$HOME/gamedeck"
repo="$root/repo"
volume=gamedeck_gamedeck-data
cd "$root"
exec 9>.update.lock
flock -n 9 || { echo "An update is already in progress."; exit 1; }
export GIT_TERMINAL_PROMPT=0
export GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o IdentitiesOnly=yes -i $HOME/.ssh/gamedeck_github_deploy"
unset GAMEDECK_IMAGE
[[ -s .env && -f compose.yaml && -d "$repo/.git" ]] || { echo "Missing deployment files"; exit 1; }
[[ $(git -C "$repo" branch --show-current) == main ]]
[[ -z $(git -C "$repo" status --porcelain) ]] || { echo "Checkout has local changes. Update stopped."; exit 1; }
git -C "$repo" fetch --no-tags origin main
git -C "$repo" merge --ff-only origin/main
revision=$(git -C "$repo" rev-parse HEAD)
[[ "$revision" == "$(git -C "$repo" rev-parse origin/main)" ]]
next="gamedeck:git-$revision"

compose() { docker compose --env-file "$root/.env" -p gamedeck -f "$root/compose.yaml" "$@"; }
container=$(compose ps -q gamedeck)
previous=$(docker inspect --format '{{.Config.Image}}' "$container")
[[ "$previous" == gamedeck:* && "$previous" == "$(compose config --images)" ]]
[[ $(docker image inspect -f '{{.Id}}' "$previous") == "$(docker inspect -f '{{.Image}}' "$container")" ]]
docker volume inspect "$volume" >/dev/null
check_site() {
    local origins origin domain route status
    origins=$(compose exec -T gamedeck python -c \
        'import os; print(os.environ["GAMEDECK_ORIGIN"]); print(os.getenv("GAMEDECK_ALT_ORIGIN", ""))') || return 1
    [[ -n "$origins" ]] || return 1
    while IFS= read -r origin; do
        origin=${origin%/}
        [[ "$origin" =~ ^https://[a-zA-Z0-9.-]+$ ]] || return 1
        domain=${origin#https://}
        local -a probe=(curl --silent --show-error --max-time 10 --noproxy '*' \
            --resolve "$domain:443:127.0.0.1" -o /dev/null -w '%{http_code}')
        for route in /healthz:200 /login:200 /api/status:401 /settings:303; do
            status=$("${probe[@]}" "$origin${route%:*}") || return 1
            [[ "$status" == "${route#*:}" ]] || { echo "Unexpected status $status for $domain $route"; return 1; }
        done
        # A valid origin should reach the login guard without triggering a sync.
        status=$("${probe[@]}" -X POST -H "Origin: $origin" -H 'X-GameDeck: 1' "$origin/api/refresh") || return 1
        [[ "$status" == 401 ]] || { echo "Unexpected origin check status $status for $domain"; return 1; }
        echo "Verified local Nginx, TLS and authentication guards for $origin."
    done <<< "$origins"
}
if [[ "$previous" == "$next" ]]; then
    check_site
    echo "GameDeck is current and healthy at $revision."
    exit 0
fi

# Leave the old service live throughout the build. Resource caps are required.
available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
space=$(df -Pm "$(docker info --format '{{.DockerRootDir}}')" | awk 'NR==2 {print $4}')
[[ $available -ge 819200 && $space -ge 2048 ]] || {
    echo "Need 800 MiB available RAM and 2 GiB free disk before building."; exit 1;
}
echo "Building $revision with limited resources."
remove_release() {
    local stale=$1
    [[ $stale =~ ^gamedeck:git-[0-9a-f]{40}$ && $stale != "$previous" ]] || return 0
    [[ $(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$stale" 2>/dev/null || true) == "${stale#gamedeck:git-}" ]] || return 0
    docker image rm "$stale" >/dev/null || echo "Retained an in-use image."
}
trap 'remove_release "$next"' EXIT
# Send only tracked files with Git modes. A private checkout can have mode
# 0600 files that the unprivileged user in the final image cannot read.
git -C "$repo" archive "$revision" | docker buildx build --load --provenance=false \
    --resource memory=640m --resource cpu-quota=65000 \
    --label "org.opencontainers.image.revision=$revision" --tag "$next" -
GAMEDECK_IMAGE="$next" docker compose --env-file .env -p gamedeck -f "$repo/compose.yaml" config --quiet
docker run --rm --pull never --network none --read-only --tmpfs /tmp:size=16m --memory 160m --cpus .5 \
    -e GAMEDECK_DB=/tmp/check.db "$next" python -c \
    'from app.db import migrate; from app.main import app, dist; migrate(); assert (dist / "index.html").is_file()'

# Take one offline snapshot. It remains in the private volume for recovery.
snapshot() {
    docker run --rm -i --pull never --network none --memory 128m --cpus .5 \
        --mount "type=volume,source=$volume,target=/srv/data" "$previous" python - "$1" <<'PY'
import os, sqlite3, sys
from contextlib import closing
live = "/srv/data/gamedeck.db"
backup = "/srv/data/pre-update.db"
src, dst = (live, backup) if sys.argv[1] == "save" else (backup, live)
with closing(sqlite3.connect("file:" + src + "?mode=ro", uri=True)) as a:
    if a.execute("PRAGMA quick_check").fetchone() != ("ok",):
        raise SystemExit("SQLite integrity check failed")
    with closing(sqlite3.connect(dst)) as b:
        a.backup(b)
        if sys.argv[1] == "restore":
            # A session revoked during the failed switch must not be revived.
            b.execute("DELETE FROM login_sessions")
            b.commit()
        if b.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise SystemExit("SQLite copy verification failed")
os.chmod(backup, 0o600)
PY
}
pin() {
    sed "s|^GAMEDECK_IMAGE=.*|GAMEDECK_IMAGE=$1|" .env > .env.next
    grep -Fxq "GAMEDECK_IMAGE=$1" .env.next
    mv -f .env.next .env
}
start() {
    compose up --wait --wait-timeout 90 --no-build --pull never --no-deps -d gamedeck
}
saved=0
rollback() {
    trap - ERR HUP INT TERM
    echo 'Update failed. Restarting the previous GameDeck release.' >&2
    if (( saved )); then
        compose stop gamedeck
        snapshot restore
    fi
    cp .previous-compose.yaml compose.yaml
    pin "$previous"
    start
    check_site
    echo "Restored $previous." >&2
    exit 1
}
cp compose.yaml .previous-compose.yaml
trap rollback ERR HUP INT TERM
compose stop gamedeck
snapshot save
saved=1
cp "$repo/compose.yaml" compose.yaml.next
mv -f compose.yaml.next compose.yaml
pin "$next"
start
check_site
trap - ERR HUP INT TERM EXIT
# Retain a rollback image. Never prune another project's images, cache or volumes.
stale=$(cat .previous-image 2>/dev/null || true)
echo "$previous" > .previous-image
if [[ "$stale" != "$next" ]]; then remove_release "$stale"; fi
echo "GameDeck is healthy on the VPS ($revision)."
