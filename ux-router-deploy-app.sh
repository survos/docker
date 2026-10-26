#!/bin/bash
# Usage: deploy_app.sh <app-dir>   Pushes main to origin then dokku; stops at the first failure; checks the live site.
set -u
app=$1
cd ~/sites/$app || exit 1
log=/private/tmp/claude-501/-Users-tac/cdabdc64-d930-4fa1-84cf-539284e5979e/scratchpad/deploy-$app.log
[ "$(git branch --show-current)" = main ] || { echo "$app: not on main"; exit 1; }
[ -z "$(git status --short)" ] || { echo "$app: working tree not clean"; exit 1; }

echo "== $app: origin"
git push origin main 2>&1 | tail -1
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "$app: origin/main != HEAD after push"; exit 1; }

echo "== $app: dokku"
git push dokku main > "$log" 2>&1
rc=$?
sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -E "remote: +http|App build failed|ERROR|Script .* returned|rejected" | head -6 | cut -c1-160
[ $rc -eq 0 ] || { echo "$app: DOKKU PUSH FAILED (rc=$rc); log: $log"; sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -B2 -A6 -E "\[KO\]|Exception|Error thrown" | head -30 | cut -c1-220; exit 1; }

url=$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -oE "https?://[a-zA-Z0-9.-]+" | grep -v "github\|heroku\|devcenter" | tail -1)
echo "== $app: live check $url"
for p in / ; do printf "   %s %s\n" "$(curl -sL -o /dev/null -w '%{http_code}' --max-time 60 "$url$p")" "$p"; done
