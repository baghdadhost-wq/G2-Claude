#!/bin/sh
# Fetch the official release, build the Arabic main, run the tests and the emulator comparison.
# Usage: ./run_all.sh [version]   (default: latest in versions.py)
set -eu
cd "$(dirname "$0")"
VERSION="${1:-$(python3 -c 'from versions import LATEST; print(LATEST)')}"
DIR="${G2_FIRMWARE:-$HOME/.g2-arabic}/$VERSION"

git submodule update --init
python3 fetch_firmware.py --version "$VERSION" --out "$DIR"
rm -f "$DIR/main-arabic.bin"
python3 build_arabic_ui.py "$DIR/main.bin" "$DIR/NotoSansArabic-Regular.ttf" "$DIR/main-arabic.bin" --version "$VERSION"
G2_FIRMWARE="$(dirname "$DIR")" python3 -m unittest discover -s tests
python3 bench.py verify
docker pull --platform linux/arm64 ghcr.io/hmmhmmhm/blackwall-renode@sha256:4f5f20c390e8c0d2b6336cdb708023cd2110e98ebaed9ae59f995bc057cbc0f8
REPORT="$DIR/report-$(date +%Y%m%d-%H%M%S)"
python3 bench.py compare --version "$VERSION" --boot "$DIR/boot.bin" --stock "$DIR/main.bin" \
    --candidate "$DIR/main-arabic.bin" --output "$REPORT"
echo "report: $REPORT/comparison.json"
