#!/bin/bash
# Invoke from a fresh, extracted source copy. No production data or external APIs.
set -euo pipefail
cd "$(dirname "$0")/.."
app=$1
h=$2
[[ "$app" == /* && "$app" != /Applications/* && "$h" == /* && ! -e "$h" && "$h" != *"Hourglass Studio"* ]] || exit 64
test "$(plutil -extract CFBundleIdentifier raw -o - "$app/Contents/Info.plist")" = studio.oryn.channel.preview.b140
mkdir -p "$h/home"
run_check(){
    local label=$1
    shift
    printf '\n[%s] %s\n' "$(date +%T)" "$label"
    "$@" >"$h/$label.log" 2>&1 || { tail -20 "$h/$label.log";return 1; }
    tail -3 "$h/$label.log"
}
export HOME="$h/home" CFFIXED_USER_HOME="$h/home" TMPDIR="$h/home/" LANG=en_US.UTF-8 ORYN_ISOLATED_PATH=1
export PATH="$app/Contents/Helpers:/usr/bin:/bin:/usr/sbin:/sbin"
unset OPENAI_API_KEY ELEVENLABS_API_KEY GEMINI_API_KEY ORYN_WORKSPACE ORYN_PROVIDER_FIXTURE ORYN_TEST_LOOPBACK TIKHUB_API_KEY
python_test(){
    local name=$1
    shift
    run_check "$name" /usr/bin/python3 -IBu "tests/$name.py" "$@"
}
# Separate working folders. All groups finish before the script returns.
native_suite(){
    for key in Round2 RecipeTest Profile21 OpenBox CanvasCheck; do
        run_check "$key" /bin/bash tests/swift21.sh "$app" "$h/$key" "$key"
    done
    python_test round2_batch "$app" "$h/Round2/root" "$h/pool"
    python_test legacy138 "$app" "$h/legacy"
}
movie_suite(){
    run_check reg /bin/bash tests/gate21.sh "$app" "$h/reg"
    python_test test_direct --candidate "$app" "$h/interface"
    python_test real 4 "$app" "$h/mixed/root" "$h/mixed"
    python_test endurance "$app" "$h/collection"
    python_test test_portrait137 "$app/Contents/Resources" "$h/portrait"
    python_test native137 "$(cd "$app" && pwd)" "portrait-$(uuidgen)"
    run_check flow /bin/bash tests/channel_flow137.sh "$h/flow" "$app" "$h/modules"
}
feature_suite(){
    python_test test_copy21
    python_test test_locked_movie "$app" "$h/locked"
    python_test test_style21
    python_test looks21 "$app" "$h/looks"
    run_check swiftc /usr/bin/swiftc -module-cache-path "$h/modules" tests/Contrast21.swift -o "$h/contrast"
    run_check contrast "$h/contrast" "$app"
    python_test palette21 "$app" "$h/palette"
    python_test test_monitor21
    python_test test_feedback21
    python_test matrix21 "$app/Contents/Resources"
    python_test learning21 "$app" "$h/learn"
    python_test boundary21
    python_test test_auto21
    python_test cruise21 "$app" "$h/cruise"
    python_test revoice21 "$app" "$h/revoice"
    python_test test_canvas21
    python_test test_sequence21
    python_test canvas_flow21 "$app" "$h/scene"
    run_check Native21 /bin/bash tests/swift21.sh "$app" "$h/Native21" Native21
    grep -q "PASS native graph" "$h/Native21.log"
    grep -q "PASS style applied" "$h/Native21.log"
    python_test test_build137
}
review_suite(){
    python_test test_proxy140 "$app/Contents/Resources"
    python_test test_feedback140 "$app/Contents/Resources"
    python_test test_poll140 "$app/Contents/Resources"
    run_check Interaction140 /bin/bash tests/swift21.sh "$app" "$h/Interaction140" Interaction140
    python_test canvas_lock140 "$app" "$h/locked-canvas"
    run_check CanvasPreview140 /bin/bash tests/swift21.sh "$app" "$h/CanvasPreview140" CanvasPreview140 "$h/locked-canvas/root"
}
review_suite & review_pid=$!
native_suite & native_pid=$!
movie_suite & movie_pid=$!
feature_suite & feature_pid=$!
status=0
for job in "$review_pid" "$native_pid" "$movie_pid" "$feature_pid"; do
    wait "$job" || status=1
done
if [[ "$status" -ne 0 ]]; then echo "FAILED. See $h";exit 1;fi
echo "PASS $h"
