#!/usr/bin/env bash
# Build the debug APK variants for the withdrawn-key retest (verifier-owned).
# Usage: build_variants.sh <detached worktree> <test pki dir> <apk output dir> <log dir>
# The denied-keys file is written only inside the disposable worktree and removed afterwards; nothing is committed.
set -u
WT=$1; PKI=$2; APKS=$3; LOGS=$4
CA_WIN=$(cygpath -w "$PKI/ca.pem")
LIST="$WT/release/trust/netvoice-comm-denied-keys.txt"
K1=$(python -c "import json,sys; print(json.load(open(sys.argv[1]))['k1'])" "$PKI/spki-sha256.json")
CA=$(python -c "import json,sys; print(json.load(open(sys.argv[1]))['ca'])" "$PKI/spki-sha256.json")
mkdir -p "$APKS" "$LOGS"
build() {  # name, extra gradle tasks
  ( cd "$WT/android" && ./gradlew.bat --offline --no-daemon "-Pnetvoice.devCommCa=$CA_WIN" :app:assembleDebug $2 \
      > "$LOGS/build-$1.log" 2>&1 )
  local code=$?
  echo "build $1: exit $code; COMM_DENIED_KEYS=$(grep -o 'COMM_DENIED_KEYS = "[^"]*"' \
      "$WT/android/app/build/generated/source/buildConfig/debug/com/netvoice/app/BuildConfig.java" 2>/dev/null)"
  [ $code -eq 0 ] && cp "$WT/android/app/build/outputs/apk/debug/app-debug.apk" "$APKS/nv150-$1.apk"
  return 0
}
rm -f "$LIST"
build normal ":app:testDebugUnitTest :app:lintDebug"
printf '# verifier test: withdraw k1 (both k1 certificates)\n%s\n\n%s  # duplicate\n' "$K1" "$K1" > "$LIST"
build denied-k1 ""
printf '%s # verifier test CA\n' "$CA" > "$LIST"
build denied-ca ""
printf '%s\n' "$(echo "$K1" | tr 'a-f' 'A-F')" > "$LIST"
build malformed ""
grep -E -i -m3 'denied|line [0-9]|malformed|lowercase' "$LOGS/build-malformed.log" | head -3
rm -f "$LIST"
git -C "$WT" status --short
