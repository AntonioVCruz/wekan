#!/usr/bin/env bash
# Install into a fresh, job-owned prefix. Never trust an interrupted installation.
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd -P)
mkdir -p "$root/.tools/tmp"
export TMPDIR="$root/.tools/tmp"
prefix=${1:?absolute fresh CLI prefix required}
[[ $prefix == "$root/.tools/"* && ! -e $prefix && ! -L $prefix ]] || {
  echo 'CLI prefix must be new and inside this checkout .tools' >&2; exit 1;
}
[[ $(realpath -m -- "$prefix") == "$prefix" ]] || { echo 'CLI prefix has an unsafe parent or traversal' >&2; exit 1; }
[[ $(node --version) == v22.15.0 ]] || { echo 'CLI requires Node 22.15.0' >&2; exit 1; }
mkdir -p "$prefix"
touch "$prefix/.installing"
# Keep the marker on error, including SIGTERM. No caller may execute this prefix.
npm install --prefix "$prefix" --save-exact --audit=false --fund=false @testrigor/testrigor-cli@3.0.0
node - "$prefix" <<'JS'
const path = require('node:path');
const pkg = require(path.join(process.argv[2], 'node_modules/@testrigor/testrigor-cli/package.json'));
if (pkg.version !== '3.0.0') process.exit(1);
JS
"$prefix/node_modules/.bin/testrigor" --version
mv "$prefix/.installing" "$prefix/.ready"
