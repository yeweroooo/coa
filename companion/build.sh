#!/usr/bin/env bash
set -euo pipefail
SDK=$HOME/Android/Sdk
BT=$SDK/build-tools/36.0.0
AJ=$SDK/platforms/android-36/android.jar
cd "$(dirname "$0")"
rm -rf build
mkdir -p build/classes build/dex build/res

"$BT/aapt2" compile --dir res -o build/res/res.zip
"$BT/aapt2" link -o build/unsigned.apk -I "$AJ" \
    --manifest AndroidManifest.xml build/res/res.zip --auto-add-overlay

javac -source 11 -target 11 -Xlint:-options -classpath "$AJ" \
    -d build/classes $(find src -name '*.java')

"$BT/d8" --lib "$AJ" --min-api 26 --output build/dex \
    $(find build/classes -name '*.class')

python3 - <<'PY'
import zipfile
with zipfile.ZipFile('build/unsigned.apk', 'a', zipfile.ZIP_DEFLATED) as z:
    z.write('build/dex/classes.dex', 'classes.dex')
PY

"$BT/zipalign" -f -p 4 build/unsigned.apk build/aligned.apk

if [ ! -f keystore.jks ]; then
    keytool -genkeypair -keystore keystore.jks -storepass aros123 -keypass aros123 \
        -alias aros -keyalg RSA -keysize 2048 -validity 10000 \
        -dname "CN=Aros Companion"
fi

"$BT/apksigner" sign --ks keystore.jks --ks-pass pass:aros123 --key-pass pass:aros123 \
    --out build/ArosCompanion.apk build/aligned.apk

"$BT/apksigner" verify --print-certs build/ArosCompanion.apk | head -2
ls -la build/ArosCompanion.apk
