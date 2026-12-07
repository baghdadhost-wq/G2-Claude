#!/bin/sh
# Fetch the official release, build the Arabic main, run the tests and the emulator comparison.
# Usage: ./run_all.sh [version]   (default: latest in versions.py)
set -eu
cd "$(dirname "$0")"
VERSION="${1:-$(python3 -c 'from versions import LATEST; print(LATEST)')}"
DIR="${G2_FIRMWARE:-$HOME/.g2-arabic}/$VERSION"

git submodule update --init
LOCAL="firmware/$VERSION"
if [ -f "$LOCAL/official-bundle.evenota" ]; then
    python3 fetch_firmware.py --version "$VERSION" --out "$DIR" \
        --bundle "$LOCAL/official-bundle.evenota" --font "$LOCAL/NotoSansArabic-Regular.ttf"
else
    python3 fetch_firmware.py --version "$VERSION" --out "$DIR"
fi
rm -f "$DIR/main-arabic.bin" "$DIR/arabic-ota.evenota"
python3 build_arabic_language.py "$DIR/main.bin" "$DIR/NotoSansArabic-Regular.ttf" "$DIR/main-arabic.bin" \
    --version "$VERSION" --report "$DIR/arabic-report.json" --preview "$DIR/arabic-preview.png"
python3 tools/preview_runtime.py "$DIR/main-arabic.bin" "$DIR/runtime-preview.png" >/dev/null
# Emulator-only variant: Arabic in the English column, so the default-language boot shows it.
rm -f "$DIR/main-arabic-emulator.bin"
python3 build_arabic_language.py "$DIR/main.bin" "$DIR/NotoSansArabic-Regular.ttf" "$DIR/main-arabic-emulator.bin" \
    --version "$VERSION" --language en >/dev/null
python3 package_ota.py "$DIR/bundle.evenota" "$DIR/main-arabic.bin" "$DIR/arabic-ota.evenota" --version "$VERSION"
G2_FIRMWARE="$(dirname "$DIR")" python3 -m unittest discover -s tests
python3 bench.py verify
docker pull --platform linux/arm64 ghcr.io/hmmhmmhm/blackwall-renode@sha256:4f5f20c390e8c0d2b6336cdb708023cd2110e98ebaed9ae59f995bc057cbc0f8
REPORT="$DIR/report-$(date +%Y%m%d-%H%M%S)"
python3 bench.py compare --version "$VERSION" --boot "$DIR/boot.bin" --stock "$DIR/main.bin" \
    --candidate "$DIR/main-arabic.bin" --output "$REPORT/italian-column" || true
python3 bench.py compare --version "$VERSION" --boot "$DIR/boot.bin" --stock "$DIR/main.bin" \
    --candidate "$DIR/main-arabic-emulator.bin" --output "$REPORT/english-column" || true
echo "reports: $REPORT/*/comparison.json  (screens: $REPORT/*/candidate/)"
