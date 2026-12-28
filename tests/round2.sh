#!/bin/bash
# Usage: round2.sh NEW_DIR CANDIDATE_APP [FROZEN_137_SOURCE]
set -euo pipefail
h=$1
app=$2
cd "$(dirname "$0")/.."
sourceDir=$PWD
flags=(-D CANDIDATE138)
[[ "$h" = /* && ! -e "$h" && "$h" != *"Hourglass Studio"* && "$app" != /Applications/* ]] || exit 64
mkdir -p "$h/home" "$h/root" "$h/stage"
cp -cR "$app" "$h/Oryn.app"
if [[ $# == 3 ]]; then
    sourceDir=$3
    flags=(-D BASELINE137)
fi
cp "$sourceDir"/src/*.swift "$h/stage/"
sed '/^@main/,$d' "$sourceDir/src/Entry.swift" >"$h/stage/Entry.swift"
if [[ $# == 3 ]]; then
    # In the temporary copy, inject a fixture URL in place of NSOpenPanel.
    # All original import, serialization, persistence and pool code runs unchanged.
    /usr/bin/python3 -IB - "$h/stage/Channel.swift" <<'PY'
import sys,difflib
from pathlib import Path
file=Path(sys.argv[1])
s=file.read_text()
start=s.index('    func addSource(){')
end=s.index('        do{\n            let data=try Data(contentsOf:url)',start)
after=s[:start]+'    func addSource(){}\n    func importSource(_ url:URL){\n'+s[end:]
file.write_text(after)
file.with_suffix('.diff').write_text(''.join(difflib.unified_diff(s.splitlines(True),after.splitlines(True),fromfile='137/Channel.swift',tofile='test/Channel.swift')))
PY
fi
swiftc -parse-as-library -target arm64-apple-macos14 -swift-version 5 -D KEYCHAIN_TEST \
    -module-cache-path "$h/../round2-modules" "${flags[@]}" \
    tests/Round2.swift "$h"/stage/*.swift -o "$h/Oryn.app/Contents/MacOS/Check"
exec /usr/bin/env -i ORYN_ISOLATED_PATH=1 HOME="$h/home" CFFIXED_USER_HOME="$h/home" TMPDIR="$h/home/" ORYN_WORKSPACE="$h/root" PATH=/usr/bin:/bin:/usr/sbin:/sbin LANG=en_US.UTF-8 "$h/Oryn.app/Contents/MacOS/Check"
