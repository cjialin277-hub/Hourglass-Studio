#!/bin/bash
# Run only against a preview bundle and a new scratch directory.
set -euo pipefail
cd "$(dirname "$0")/.."
app=$1
out=$2
[[ "$app" == /* && "$out" == /* && "$app" != /Applications/* && "$out" != *'Hourglass Studio'* && ! -e "$out" ]] || exit 64
test "$(plutil -extract CFBundleIdentifier raw -o - "$app/Contents/Info.plist")" = studio.oryn.channel.preview.b140
mkdir -p "$out/home" "$out/log"
export HOME="$out/home" CFFIXED_USER_HOME="$out/home" TMPDIR="$out/home/" PATH="$app/Contents/Helpers:/usr/bin:/bin:/usr/sbin:/sbin" LANG=en_US.UTF-8 ORYN_ISOLATED_PATH=1
check_suite(){
 local key=$1
 shift
 /usr/bin/python3 -IBu "tests/$key.py" "$@" > "$out/log/$key.log" 2>&1 || { tail -22 "$out/log/$key.log";return 1; }
 printf '%s ' "$key"
 grep '^Ran ' "$out/log/$key.log" || echo PASS
}
check_suite verify_package137 "$app"
for name in test_store test_lifecycle137 test_providers test_cloud137 test_direct; do check_suite "$name"; done
check_suite test_regressions137 "$app"
check_suite gates "$app"
check_suite batch_faults "$app/Contents/Resources"
check_suite test_worker "$app" "$out/log/metrics.json"
test "$(awk '/^Ran [0-9]+ tests/{sum+=$2} END{print sum}' "$out"/log/*.log)" = 88
echo 'PASS 88/88 baseline'
check_suite test_runtime "$app" --movie
