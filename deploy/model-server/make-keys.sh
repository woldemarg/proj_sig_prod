#!/usr/bin/env bash
# Writes the gateway's key to the embeddings server (.env) and one key per user (nginx/keys.map), and prints each
# user's key once. A rerun replaces every user's key and keeps .env, so that no model restarts: ./make-keys.sh user1 user2
set -euo pipefail
umask 077
cd "$(dirname "$0")"

[ $# -gt 0 ] || { echo "usage: $0 user..." >&2; exit 2; }
for user in "$@"; do
  [[ $user =~ ^[A-Za-z0-9_-]+$ ]] || { echo "a name is letters, digits, _ and -: $user" >&2; exit 2; }
done
[ -z "$(printf '%s\n' "$@" | sort | uniq -d)" ] || { echo "a name is repeated" >&2; exit 2; }

map="" shown=""
for user in "$@"; do
  key=$(openssl rand -hex 24)
  map+="\"Bearer $key\" $user;"$'\n'
  shown+="$user  $key"$'\n'
done
if [ ! -s .env ]; then
  backend=$(openssl rand -hex 32)
  printf 'BACKEND_KEY=%s\n' "$backend" > .env.new
  mv .env.new .env
fi
printf '%s' "$map" > nginx/keys.map.new
mv nginx/keys.map.new nginx/keys.map
printf '%s' "$shown"
