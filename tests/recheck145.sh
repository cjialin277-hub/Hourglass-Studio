#!/bin/bash
# With no arguments, run next to the two release zips. From source pass a preview .app.
set -euo pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd -P)"
if [[ "${1:-}" != --isolated ]]; then
    dest="$(mktemp -d /private/tmp/oryn145-audit.XXXXXXXX)"
    echo "Isolated audit $dest"
    mkdir -p "$dest/home"
    if [[ $# == 0 ]];then
        cd "$here"
        for name in Oryn-2.2.0-145-source.zip Oryn-2.2.0-145-arm64.zip;do
            if [[ -f SHA256SUMS.txt ]];then
                awk -v n="./$name" '$2==n {print;found=1} END{exit !found}' SHA256SUMS.txt | shasum -a 256 -c -
            fi
            /usr/bin/unzip -q "$name" -d "$dest"
        done
    else
        [[ $# == 1 && -d "$1" && -f "$here/../build.py" ]] || exit 64
        app="$(cd "$1" && pwd -P)"
        [[ "$app" != /Applications/* && "$app" != *"Hourglass Studio"* && "$app" == */Oryn.app ]] || exit 64
        cp -cR "$app" "$dest/Oryn.app"
        cp -cR "$(cd "$here/.." && pwd -P)" "$dest/Oryn-2.2.0-145"
    fi
    cd "$dest/Oryn-2.2.0-145"
    exec /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME="$dest/home" CFFIXED_USER_HOME="$dest/home" TMPDIR="$dest/home/" LANG=en_US.UTF-8 ORYN_ISOLATED_PATH=1 /bin/bash tests/recheck145.sh --isolated
fi
cd "$here/.."
d="$(cd .. && pwd -P)"
[[ "$d" == /private/tmp/oryn145-audit.* && "$PWD" == "$d/Oryn-2.2.0-145" && "$HOME" == "$d/home" && ! -e "$d/verify" ]] || exit 64
app="$d/Oryn.app"
test "$(plutil -extract CFBundleIdentifier raw -o - "$app/Contents/Info.plist")" = studio.oryn.channel.preview.b145
codesign --verify --deep --strict "$app"
h="$d/extra"
r="$app/Contents/Resources"
mkdir -p "$h"
export PATH="$app/Contents/Helpers:$PATH"
check(){
    local key=$1
    shift
    echo "[$(date +%T)] $key"
    "$@" >"$h/$key.log" 2>&1 || { tail -20 "$h/$key.log";return 1; }
    tail -3 "$h/$key.log"
}
py(){ local name=$1;shift;check "$name" /usr/bin/python3 -IBu "tests/$name.py" "$@"; }
host(){ local name=$1;shift;check "$name" /bin/bash tests/swift21.sh "$app" "$h/$name" "$name" "$@"; }
imaging(){
    py probe143 "$app" "$h/probe143"
    py amount_flow144 "$app" "$h/amount144"
    py visual144 "$app" "$h/visual144"
}
contracts(){
    check test_eleven141 /usr/bin/env ORYN_TEST_LOOPBACK=1 /usr/bin/python3 -IBu tests/test_eleven141.py "$app"
    py test_proxy141
    py test_custom141 "$r"
    py test_vidmuse141 "$app"
    host Presenter141
    py avatar141 "$app" "$h/board" "$h/Presenter141/root"
    host Native141 "$h/board/root"
    host Models141
    host Eleven141
    py test_rotation142 "$r"
    host Rotation142
    py test_avatar142 "$app"
    py test_vidmuse142 "$app"
    py test_cues143 "$r"
    py test_pack143
    py test_layout144
    py test_amount144 "$r"
    py test_semantic144
    py test_revision143
    py test_produce143
    py test_session143
    py test_analyze143 "$r"
    py deep_flow143 "$app" "$h/deep"
    host Deep143
    host Pack143
    py test_canvas143 "$app" "$h/canvas143"
    py revisions_flow143 "$app" "$h/revisions143"
    py kit143 "$app" "$h/kit143"
    py layout_flow144 "$app" "$h/layout144"
}
supplement(){
    py story_batch "$app" "$h/short"
    host ReviewFlow "$h/short/root"
    py check_gui_edit "$h/ReviewFlow/root"
    py test_jianying "$r" "$h/ReviewFlow/root" "$h/short/root" "$h/drafts"
    py stage_render "$h/render" "$r"
}
baseline(){
    /bin/bash tests/recheck21.sh "$app" "$d/verify" > "$d/baseline.log" 2>&1 || { tail -30 "$d/baseline.log"; return 1; }
    echo "PASS recheck21.sh"
    local mixed="$d/verify/mixed/root"
    py rail_fixture137 "$h/rail" "$d/verify/portrait/workspace" "$mixed"
    check rail-build /usr/bin/swiftc -module-cache-path "$h/modules" -swift-version 5 -parse-as-library -target arm64-apple-macos14 src/ShotRail.swift src/WorkspacePath.swift tests/RailPerformance.swift -o "$h/railcheck"
    check rail "$h/railcheck" "$h/rail"
    py test_edit "$r" "$mixed" 10
}
imaging & pictures=$!
baseline & main=$!
contracts & features=$!
supplement & editor=$!
status=0
for pid in "$pictures" "$main" "$features" "$editor"; do wait "$pid" || status=1; done
if [[ "$status" != 0 ]];then echo "FAILED. See $d";exit 1;fi
py idle "$app" "$h/idle"
echo "PASS Build 145. See $d"
