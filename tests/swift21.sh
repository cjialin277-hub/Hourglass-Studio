#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
app=$1
h=$2
testfile=$3
[[ "$app" == /* && "$app" != /Applications/* && "$h" == /* && ! -e "$h" && "$h" != *"Hourglass Studio"* ]] || exit 64
test "$(plutil -extract CFBundleIdentifier raw -o - "$app/Contents/Info.plist")" = studio.oryn.channel.preview.b140
mkdir -p "$h/home" "$h/root" "$h/images"
cp -cR "$app" "$h/Oryn.app"
sed '/^@main/,$d' src/Entry.swift >"$h/Entry.swift"
if [[ $# -ge 4 ]];then cp -cRp "$4/." "$h/root/";fi
swiftc -parse-as-library -module-cache-path "$h/../modules" -swift-version 5 -target arm64-apple-macos14 -D KEYCHAIN_TEST -suppress-warnings -whole-module-optimization "$h/Entry.swift" "tests/$testfile.swift" $(find src -name '*.swift' ! -name Entry.swift ! -name StageWebKitHelper.swift) -o "$h/Oryn.app/Contents/MacOS/Check"
exec /usr/bin/env -i ORYN_ISOLATED_PATH=1 ORYN_WORKSPACE="$h/root" ORYN_IMAGES="$h/images" HOME="$h/home" CFFIXED_USER_HOME="$h/home" TMPDIR="$h/home/" PATH=/usr/bin:/bin:/usr/sbin:/sbin LANG=en_US.UTF-8 "$h/Oryn.app/Contents/MacOS/Check" "$h/home"
