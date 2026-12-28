set -eu
h=$1
mkdir -p "$h/home" "$h/root"
cp -cR "$2" "$h/Oryn.app"
cd "$(dirname "$0")"/..
sed '/^@main/,$d' src/Entry.swift > "$h/Package.swift"
swiftc -parse-as-library -module-cache-path "$3" -swift-version 5 -target arm64-apple-macos14 -suppress-warnings -D KEYCHAIN_TEST "$h/Package.swift" tests/OpenBox.swift $(find src -name '*.swift' ! -name Entry.swift ! -name StageWebKitHelper.swift) -o "$h/Oryn.app/Contents/MacOS/Check"
exec /usr/bin/env -i ${4:+TEST_CLONE="$4"} ORYN_ISOLATED_PATH=1 HOME="$h/home" CFFIXED_USER_HOME="$h/home" TMPDIR="$h/home/" ORYN_WORKSPACE="$h/root" PATH=/usr/bin:/bin:/usr/sbin:/sbin LANG=en_US.UTF-8 "$h/Oryn.app/Contents/MacOS/Check"
