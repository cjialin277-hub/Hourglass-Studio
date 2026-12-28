#!/bin/bash
set -euo pipefail
h=$1
test ! -e "$h"
mkdir -p "$h/home" "$h/root" "$h/bin"
cp -cR "$2" "$h/Oryn.app"
cd "$(dirname "$0")"/..
sed '/^@main/,$d' src/Entry.swift > "$h/Package.swift"
swiftc -parse-as-library -module-cache-path "$3" -target arm64-apple-macos14 -swift-version 5 "$h/Package.swift" tests/ChannelFlow137.swift $(find src -name '*.swift' ! -name Entry.swift ! -name StageWebKitHelper.swift) -o "$h/Oryn.app/Contents/MacOS/Check"
cat > "$h/bin/opencode" <<'FIXTURE'
#!/usr/bin/python3 -I
from pathlib import Path
import json,sys,time
root=Path(__file__).resolve().parents[1]/'root'
prompt=sys.stdin.read()
assert 'local-animation-stub' in sys.argv
if '中断测试' in prompt:
    (root/'blocked').touch()
    time.sleep(90)
    sys.exit(1)
assert '主机机柜' in prompt and 'createScene' in prompt
(root/'motion').touch()
code='export function createScene(kit,spec){return (frame,t,p)=>{kit.miniServer(0,0,.94,.84,p);kit.orbitRing(0,0,.75,kit.accent,p)}}'
print('warning: local fixture')
print(json.dumps({'type':'text','part':{'text':'preface { note\n'+json.dumps({'code':code})}}))
FIXTURE
chmod 700 "$h/bin/opencode"
exec /usr/bin/env -i ORYN_ISOLATED_PATH=1 HOME="$h/home" CFFIXED_USER_HOME="$h/home" TMPDIR="$h/home/" ORYN_WORKSPACE="$h/root" PATH="$h/bin:/usr/bin:/bin:/usr/sbin:/sbin" LANG=en_US.UTF-8 "$h/Oryn.app/Contents/MacOS/Check"
