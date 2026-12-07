#!/usr/bin/env bash
# Deploy WorkfinderX on the production host.
#
# Layout it expects (see docker-compose.yml one level above the repo):
#   <stack>/docker-compose.yml   compose file (kept outside the repo)
#   <stack>/.env                 secrets (kept outside the repo)
#   <stack>/src/                 this repo
#   <stack>/backups/             database backups written by this script
#
# Usage, from anywhere:
#   ssh wfx-server /opt/sanambir-stack/workfinderx/src/scripts/deploy.sh          # deploy origin/main
#   ssh wfx-server /opt/sanambir-stack/workfinderx/src/scripts/deploy.sh <commit> # deploy / roll back to a commit
#
# Steps: refuse on local edits -> back up the DB -> update the code ->
# build -> run backend tests in the new image -> restart -> wait for health ->
# prune old images. SKIP_TESTS=1 skips the tests (emergencies only).
#
# Never add `docker compose down -v` here: -v deletes the database volume.
#
# Everything lives in main(), which bash parses in full before running it, so
# the script can safely replace its own file when it checks out new code.

set -euo pipefail

main() {
  local target="${1:-}"
  local script_dir stack_dir src_dir backup_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  src_dir="$(cd "$script_dir/.." && pwd)"
  stack_dir="$(cd "$src_dir/.." && pwd)"
  backup_dir="$stack_dir/backups"
  local backend=workfinderx-backend
  local keep_backups=10

  [[ -f "$stack_dir/docker-compose.yml" ]] || die "no docker-compose.yml in $stack_dir"
  cd "$stack_dir"

  # 1. Local edits on the server would be silently overwritten by the checkout.
  if [[ -n "$(git -C "$src_dir" status --porcelain --untracked-files=no)" ]]; then
    git -C "$src_dir" status --short
    die "src/ has local changes. Commit them to the repo (or discard them) first."
  fi

  local free_mb
  free_mb=$(df -Pm / | awk 'NR==2 {print $4}')
  if (( free_mb < 1024 )); then
    step "Only ${free_mb} MB free, pruning before the build"
    docker image prune -f >/dev/null
    docker builder prune -f >/dev/null
  fi

  # 2. Back up the database before anything changes.
  step "Backing up the database"
  mkdir -p "$backup_dir"
  local stamp backup_file
  stamp=$(date +%Y%m%d-%H%M%S)
  backup_file="$backup_dir/workfinderx-$stamp.db"
  if [[ "$(docker inspect -f '{{.State.Running}}' "$backend" 2>/dev/null)" == "true" ]]; then
    # sqlite's online backup gives a consistent copy even while the app writes.
    docker exec "$backend" python -c "
import os, sqlite3
src = sqlite3.connect(os.environ.get('DB_PATH', '/app/data/workfinderx.db'))
dst = sqlite3.connect('/tmp/deploy-backup.db')
src.backup(dst); dst.close(); src.close()"
    docker cp "$backend:/tmp/deploy-backup.db" "$backup_file" >/dev/null
    docker exec "$backend" rm -f /tmp/deploy-backup.db
  else
    # Backend is down: copy the file straight out of the volume.
    docker run --rm -v workfinderx_db_data:/data:ro -v "$backup_dir":/backup alpine \
      cp /data/workfinderx.db "/backup/$(basename "$backup_file")"
  fi
  [[ -s "$backup_file" ]] || die "backup is missing or empty: $backup_file"
  echo "  $backup_file ($(du -h "$backup_file" | cut -f1))"
  ls -1t "$backup_dir"/workfinderx-*.db | tail -n +$((keep_backups + 1)) | xargs -r rm -f

  # 3. Update the code. checkout -B (not pull) also copes with force-pushed history.
  local previous
  previous=$(git -C "$src_dir" rev-parse --short HEAD)
  step "Updating code (currently $previous)"
  git -C "$src_dir" fetch --quiet --force --prune origin
  if [[ -n "$target" ]]; then
    git -C "$src_dir" checkout --quiet --detach "$target"
  else
    git -C "$src_dir" checkout --quiet -B main origin/main
  fi
  echo "  now at $(git -C "$src_dir" log --oneline -1)"

  # 4. Build, test, then restart.
  local build_log
  build_log=$(mktemp)
  step "Building images"
  if ! docker compose build >"$build_log" 2>&1; then
    tail -40 "$build_log"
    rm -f "$build_log"
    die "build failed; the old containers are still running. Code is now at $(git -C "$src_dir" rev-parse --short HEAD), was $previous."
  fi

  # Run the backend tests inside the image we just built, before touching the
  # running containers. Set SKIP_TESTS=1 to bypass in an emergency.
  if [[ "${SKIP_TESTS:-0}" != "1" ]]; then
    step "Running backend tests in the new image"
    if ! docker run --rm -e PYTHONDONTWRITEBYTECODE=1 --entrypoint sh workfinderx-backend:latest -c \
        "pip install -q --no-cache-dir --disable-pip-version-check pytest >/dev/null 2>&1 && python -m pytest -q -p no:warnings -p no:cacheprovider" \
        >"$build_log" 2>&1; then
      tail -40 "$build_log"
      rm -f "$build_log"
      die "tests failed; the old containers are still running. Fix and redeploy, or go back with: $script_dir/deploy.sh $previous"
    fi
    tail -1 "$build_log"
  fi

  step "Restarting containers"
  if ! docker compose up -d >"$build_log" 2>&1; then
    tail -40 "$build_log"
    rm -f "$build_log"
    die "docker compose up failed. Roll back with: $script_dir/deploy.sh $previous"
  fi
  grep -E '^ *Container ' "$build_log" || true
  rm -f "$build_log"

  # 5. Wait for the backend health check, then make sure nginx can reach it.
  step "Waiting for the backend to report healthy"
  local status="" i
  for i in $(seq 1 30); do
    status=$(docker inspect -f '{{.State.Health.Status}}' "$backend" 2>/dev/null || echo missing)
    [[ "$status" == "healthy" ]] && break
    sleep 3
  done
  if [[ "$status" != "healthy" ]]; then
    docker compose logs --tail 40 backend
    echo
    echo "Backend is '$status'. To roll back:"
    echo "  $script_dir/deploy.sh $previous"
    echo "The pre-deploy database backup is $backup_file"
    exit 1
  fi
  if ! docker exec "$backend" python -c "import urllib.request; urllib.request.urlopen('http://frontend/', timeout=5)" 2>/dev/null; then
    docker compose logs --tail 20 frontend
    die "frontend is not answering. Roll back with: $script_dir/deploy.sh $previous"
  fi
  echo "  backend healthy, frontend answering"

  # 6. The disk is small: drop dangling images and build cache.
  step "Pruning old images"
  docker image prune -f | tail -1
  docker builder prune -f 2>/dev/null | tail -1
  df -h / | awk 'NR==2 {print "  disk: " $3 " used, " $4 " free"}'

  echo
  echo "Deployed $(git -C "$src_dir" rev-parse --short HEAD) (was $previous)."
  echo "Roll back with: $script_dir/deploy.sh $previous"
}

step() { printf '\n== %s\n' "$*"; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

main "$@"
