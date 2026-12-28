set -e
h=$1
cd "$(dirname "$0")"/..
sed '/^@main/,$d' src/Entry.swift > "$h/Package.swift"
swiftc -target arm64-apple-macos14 -parse-as-library -module-cache-path "${2:-$h/modules}" -swift-version 5 "$h/Package.swift" tests/ReviewFlow.swift $(find src -name '*.swift' ! -name Entry.swift ! -name StageWebKitHelper.swift) -o "$h/Oryn.app/Contents/MacOS/Check"
exec /usr/bin/env -i ORYN_ISOLATED_PATH=1 HOME="$h/home" CFFIXED_USER_HOME="$h/home" TMPDIR="$h/home/" ORYN_WORKSPACE="$h/root" PATH=/usr/bin:/bin:/usr/sbin:/sbin LANG=en_US.UTF-8 "$h/Oryn.app/Contents/MacOS/Check"
