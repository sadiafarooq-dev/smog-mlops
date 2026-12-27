#!/usr/bin/env bash
# Builds the Android app (app/clearsky.apk). It needs no Android Studio.
# On Ubuntu:  sudo apt install openjdk-21-jdk aapt apksigner zipalign dalvik-exchange libandroid-23-java
# The signing key is made once and is never saved in the project.
set -euo pipefail
cd "$(dirname "$0")"
JAR="${ANDROID_JAR:-/usr/lib/android-sdk/platforms/android-23/android.jar}"
KEY="${CLEARSKY_KEY:-$HOME/.clearsky/app.jks}"
PASS_FILE="${KEY%.jks}.pass"
OUT=$(mktemp -d); trap 'rm -rf "$OUT"' EXIT
mkdir -p "$OUT/gen" "$OUT/classes"
if [ ! -f "$KEY" ]; then
  mkdir -p "$(dirname "$KEY")"; (umask 077; head -c 24 /dev/urandom | base64 | tr -d '/+=' > "$PASS_FILE")
  keytool -genkeypair -keystore "$KEY" -storepass:file "$PASS_FILE" -alias app -keyalg RSA -keysize 2048 \
    -validity 10000 -dname "CN=ClearSky Pakistan" 
fi
aapt package -f -m -J "$OUT/gen" -M AndroidManifest.xml -S res -I "$JAR" -0 arsc -F "$OUT/app.apk"
javac -nowarn -encoding UTF-8 -source 8 -target 8 -bootclasspath "$JAR" -d "$OUT/classes" \
  $(find src "$OUT/gen" -name '*.java')
dalvik-exchange --dex --min-sdk-version=23 --output="$OUT/classes.dex" "$OUT/classes"
(cd "$OUT" && aapt add app.apk classes.dex > /dev/null)
zipalign -f 4 "$OUT/app.apk" "$OUT/aligned.apk"
apksigner sign --ks "$KEY" --ks-pass "file:$PASS_FILE" --out ../app/clearsky.apk "$OUT/aligned.apk"
rm -f ../app/clearsky.apk.idsig
apksigner verify --verbose ../app/clearsky.apk | head -5
