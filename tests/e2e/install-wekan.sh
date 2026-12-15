#!/usr/bin/env bash
set -euo pipefail
umask 077

usage() {
  cat <<'EOF'
Usage: bash tests/e2e/install-wekan.sh build
       bash tests/e2e/install-wekan.sh {install|status|logs|restart|stop|reset} [primary|dev-a|dev-b]

Set WEKAN_E2E_SOURCE to a dedicated checkout and WEKAN_E2E_REVISION to its full
commit SHA. Set WEKAN_E2E_STATE to relocate the local fixture directory.
EOF
}

die() { printf 'wekan-e2e: %s\n' "$*" >&2; exit 1; }

action=${1:-help}
lane=${2:-primary}
case "$action" in
  help|-h|--help) usage; exit 0 ;;
  build|install|status|logs|restart|stop|reset) ;;
  *) usage >&2; exit 2 ;;
esac
case "$lane" in
  primary) offset=0 ;;
  dev-a) offset=1 ;;
  dev-b) offset=2 ;;
  *) die "unknown fixture: $lane" ;;
esac
[[ $# -le 2 && ( "$action" != build || $# -eq 1 ) ]] || die 'unexpected arguments'
[[ "$(uname -s)" == Linux ]] || die 'run this installer in Linux'

script_repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
source_dir=$(cd -- "${WEKAN_E2E_SOURCE:-$script_repo}" && pwd -P)
revision=${WEKAN_E2E_REVISION:-}
[[ $revision =~ ^[0-9a-f]{40}$ ]] || die 'set WEKAN_E2E_REVISION to the full source commit SHA'
[[ "$(git -C "$source_dir" rev-parse HEAD)" == "$revision" ]] || die 'source checkout differs from requested revision'
bundle="$source_dir/.build/bundle"
state_dir=${WEKAN_E2E_STATE:-$source_dir/.tools/wekan-e2e}
[[ $state_dir == /* && $state_dir != / ]] || die 'fixture state must be an absolute directory'
mkdir -p -- "$state_dir"
state_dir=$(realpath -e -- "$state_dir")
[[ $state_dir != / && -O $state_dir ]] || die 'fixture state must be owned by the current user'
for item in .lock .fixture-root provenance source-hashes node-path build-started "$lane"; do
  [[ ! -L "$state_dir/$item" ]] || die "refusing symbolic link in fixture root: $item"
done
exec 9>"$state_dir/.lock"
flock -x 9
identity=$(printf '%s\n%s\nhost=%s\napi=true' "$source_dir" "$revision" "${WEKAN_E2E_HOST_OVERRIDE:-lane-default}")
if [[ -e "$state_dir/.fixture-root" ]]; then
  [[ "$(<"$state_dir/.fixture-root")" == "$identity" ]] ||
    die 'fixture state belongs to another source checkout or revision'
else
  [[ -z "$(find "$state_dir" -mindepth 1 -maxdepth 1 ! -name .lock -print -quit)" ]] ||
    die 'fixture state is not empty and was not initialized by this installer'
  printf '%s\n' "$identity" > "$state_dir/.fixture-root"
fi

build_hashes() {
  (cd "$bundle" && sha256sum main.js star.json programs/server/program.json)
}

verify_build() {
  [[ ! -e "$state_dir/build-started" ]] || die 'interrupted build; use a fresh dedicated checkout/state'
  [[ -r "$state_dir/provenance" && -r "$state_dir/node-path" && -r "$state_dir/source-hashes" ]] ||
    die 'source build evidence is missing; run build first'
  [[ "$(head -n 1 "$state_dir/provenance")" == "source=$revision" ]] ||
    die 'recorded build revision differs from requested revision'
  (cd "$bundle" && sha256sum -c "$state_dir/source-hashes" --status) ||
    die 'bundle fingerprints changed; use a fresh dedicated build state'
  node_bin=$(<"$state_dir/node-path")
  mongod="$(dirname -- "$(dirname -- "$node_bin")")/mongodb/bin/mongod"
  [[ $node_bin == /* && -x $node_bin && -x $mongod ]] ||
    die 'Meteor bundle runtime or bundled mongod is missing'
}

if [[ $action == build ]]; then
  cd -- "$source_dir"
  if [[ -e "$state_dir/provenance" ]]; then
    verify_build
    cat "$state_dir/provenance"
    exit 0
  fi
  # A terminated build cannot be mistaken for a reusable completed bundle.
  [[ ! -e "$state_dir/build-started" ]] ||
    die 'interrupted build; inspect it and use a fresh dedicated checkout/state'
  changed=$(git status --porcelain --untracked-files=all -- . \
    ':(exclude)tests/e2e/install-wekan.sh' ':(exclude)tests/e2e/README.md')
  [[ -z $changed ]] || die 'source checkout has changes; use a dedicated clean checkout'
  meteor_release=$(<.meteor/release)
  expected_node=$(sed -n 's/.*NODE_VERSION=\(v[^ ]*\) .*/\1/p' Dockerfile)
  expected_npm=$(sed -n 's/.*NPM_VERSION=\([^ ]*\) .*/\1/p' Dockerfile)
  [[ "$(node --version)" == "$expected_node" && "$(npm --version)" == "$expected_npm" ]] ||
    die "the checkout requires Node $expected_node and npm $expected_npm"
  [[ "$(meteor --version)" == "Meteor ${meteor_release#METEOR@}" ]] ||
    die "the checkout requires $meteor_release"
  printf '%s\n' "$revision" > "$state_dir/build-started"
  mkdir -p -- "$source_dir/.tools/tmp"
  export TMPDIR="$source_dir/.tools/tmp"
  npm ci --audit=false --fund=false
  meteor build .build --directory
  meteor npm install --prefix "$bundle/programs/server" --audit=false --fund=false
  git diff --quiet HEAD -- || die 'the build changed tracked files; inspect the dedicated checkout'
  node_bin=$(meteor node -e 'process.stdout.write(process.execPath)')
  [[ $node_bin == /* && -x $node_bin ]] || die 'cannot determine Meteor bundle Node'
  mongod="$(dirname -- "$(dirname -- "$node_bin")")/mongodb/bin/mongod"
  [[ -x $mongod ]] || die 'Meteor did not supply mongod for this host'
  "$node_bin" -e '
    const manifest = require(process.argv[1]);
    if (manifest.meteorRelease !== process.argv[2]) process.exit(1);
    require(process.argv[3]);
  ' "$bundle/star.json" "$meteor_release" "$source_dir/node_modules/mongodb"
  runtime_version=$("$node_bin" --version)
  database_version=$("$mongod" --version | sed -n '1p')
  build_hashes > "$state_dir/source-hashes"
  printf '%s\n' "$node_bin" > "$state_dir/node-path"
  printf 'source=%s\nframework=%s\ntool_node=%s\ntool_npm=%s\nbundle_node=%s\ndatabase=%s\n' \
    "$revision" "$meteor_release" "$expected_node" "$expected_npm" "$runtime_version" \
    "$database_version" > "$state_dir/provenance"
  cat "$state_dir/provenance"
  rm -f -- "$state_dir/build-started"
  exit 0
fi

lane_dir="$state_dir/$lane"
active="$lane_dir/current"
app_port=$((17300 + offset))
db_port=$((27300 + offset))
host="wekan-$lane.localhost"
if [[ -n ${WEKAN_E2E_HOST_OVERRIDE:-} ]]; then
  [[ $lane == primary && $WEKAN_E2E_HOST_OVERRIDE == localhost ]] || die 'unsupported fixture host override'
  host=localhost
fi
url="http://$host:$app_port"
mongo_url="mongodb://127.0.0.1:$db_port/wekan_${lane//-/_}?directConnection=true"
[[ ! -L "$active" ]] || die 'fixture state is a symbolic link'
for item in mongo.pid mongo.log wekan.pid wekan.log; do
  [[ ! -L "$active/$item" ]] || die "fixture entry is a symbolic link: $item"
done
boot_id=$(</proc/sys/kernel/random/boot_id)

process_start() {
  local stat
  local -a fields
  [[ $1 =~ ^[1-9][0-9]*$ ]] || return 1
  { IFS= read -r stat < "/proc/$1/stat"; } 2>/dev/null || return 1
  read -ra fields <<< "${stat##*) }"
  [[ ${fields[0]:-Z} != Z && -n ${fields[19]:-} ]] || return 1
  printf '%s\n' "${fields[19]}"
}

running() {
  local recorded recorded_boot
  [[ -f "$active/$1.pid" && ! -L "$active/$1.pid" ]] || return 1
  read -r pid recorded recorded_boot < "$active/$1.pid" || return 1
  [[ $recorded_boot == "$boot_id" && -n $recorded && $(process_start "$pid") == "$recorded" ]]
}

stop_process() {
  local entry=$1 attempt
  if running "$entry"; then
    kill -TERM "$pid"
    for ((attempt=0; attempt<45; attempt++)); do
      running "$entry" || break
      sleep 1
    done
    running "$entry" && die "$entry is still running; inspect its log before retrying"
  fi
  rm -f -- "$active/$entry.pid"
}

launch() {
  local entry=$1 start
  shift
  setsid "$@" 9>&- </dev/null >>"$active/$entry.log" 2>&1 &
  local child=$!
  start=$(process_start "$child") || return 1
  printf '%s %s %s\n' "$child" "$start" "$boot_id" > "$active/$entry.pid"
}

http_ready() {
  local page sockjs
  owns_port wekan "$app_port" &&
    page=$(curl -fsS --noproxy '*' --max-time 4 --resolve "$host:$app_port:127.0.0.1" "$url/sign-in") &&
    [[ $page == *'__meteor_runtime_config__'* ]] &&
    sockjs=$(curl -fsS --noproxy '*' --max-time 4 --resolve "$host:$app_port:127.0.0.1" "$url/sockjs/info") &&
    [[ $sockjs == *'"websocket"'* ]]
}

db_ready() {
  owns_port mongo "$db_port" && "$node_bin" -e '
    const { MongoClient } = require(process.argv[1]);
    const client = new MongoClient(process.argv[2], {serverSelectionTimeoutMS: 1500});
    client.db().command({ping: 1})
      .then(({ok}) => { if (ok !== 1) process.exitCode = 1; })
      .catch(() => { process.exitCode = 1; })
      .finally(() => client.close());
  ' "$source_dir/node_modules/mongodb" "$mongo_url"
}

owns_port() {
  local listeners
  running "$1" || return 1
  listeners=$(ss -Hltnp "sport = :$2") || return 1
  [[ $listeners == *"pid=$pid,"* ]]
}

wait_ready() {
  local entry=$1 probe=$2 limit=$3 attempt
  for ((attempt=0; attempt<limit; attempt++)); do
    running "$entry" || return 1
    if "$probe" 2>/dev/null; then return 0; fi
    sleep 1
  done
  return 1
}

require_free_port() {
  local listeners
  listeners=$(ss -Hlt "sport = :$1") || die "could not inspect port $1"
  [[ -z $listeners ]] || die "port $1 is already in use"
}

start_fixture() {
  local new_db=false
  if ! running mongo; then require_free_port "$db_port"; fi
  if ! running wekan; then require_free_port "$app_port"; fi
  for directory in "$active" "$active/db" "$active/writable" "$active/home" "$active/tmp"; do
    [[ ! -L $directory ]] || die "fixture path is a symbolic link: $directory"
    mkdir -p -- "$directory"
  done
  if ! running mongo; then
    launch mongo "$mongod" --bind_ip 127.0.0.1 --port "$db_port" --dbpath "$active/db" ||
      die "could not launch MongoDB; see $active/mongo.log"
    new_db=true
  fi
  if ! wait_ready mongo db_ready 40; then
    if $new_db; then stop_process mongo; fi
    die "MongoDB failed readiness; see $active/mongo.log"
  fi
  if ! running wekan; then
    if ! launch wekan env -i PATH="$(dirname -- "$node_bin"):/usr/bin:/bin" \
      HOME="$active/home" TMPDIR="$active/tmp" XDG_CACHE_HOME="$active/home/.cache" \
      LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}" \
      BIND_IP=127.0.0.1 PORT="$app_port" ROOT_URL="$url" MONGO_URL="$mongo_url" \
      WITH_API=true WRITABLE_PATH="$active/writable" DDP_TRANSPORT=sockjs METEOR_REACTIVITY_ORDER=polling \
      "$node_bin" "$bundle/main.js" || ! wait_ready wekan http_ready 90; then
      stop_process wekan
      if $new_db; then stop_process mongo; fi
      die "WeKan failed readiness; see $active/wekan.log"
    fi
  else
    wait_ready wekan http_ready 15 || die "existing WeKan process is unhealthy; see $active/wekan.log"
  fi
  printf '%s ready at %s (MongoDB 127.0.0.1:%s, source %s)\n' "$lane" "$url" "$db_port" "$revision"
}

case "$action" in
  install) verify_build; start_fixture ;;
  restart) verify_build; stop_process wekan; stop_process mongo; start_fixture ;;
  stop) stop_process wekan; stop_process mongo ;;
  reset)
    verify_build
    stop_process wekan
    stop_process mongo
    if [[ -d $active ]]; then
      retired="$lane_dir/retired-$(date -u +%Y%m%dT%H%M%S)-$$"
      mv -T --no-clobber -- "$active" "$retired"
      [[ ! -e $active ]] || die 'could not retire the old fixture'
      printf 'Previous fixture retained at %s\n' "$retired"
    fi
    start_fixture ;;
  status)
    verify_build
    running mongo && running wekan && db_ready && http_ready ||
      die "$lane is not ready; see $active"
    printf '%s ready at %s (MongoDB 127.0.0.1:%s, source %s)\n' "$lane" "$url" "$db_port" "$revision" ;;
  logs)
    [[ -f "$active/mongo.log" || -f "$active/wekan.log" ]] || die "no logs for $lane"
    for service in mongo wekan; do
      if [[ -f "$active/$service.log" ]]; then tail -n 60 -- "$active/$service.log"; fi
    done ;;
esac
