# Notices

- **Even Realities firmware** is not included. `fetch_firmware.py` downloads the official
  bundle from Even's CDN to a private directory and verifies its SHA-256.
- **Blackwall** (https://github.com/hmmhmmhm/blackwall, commit `f8f632ae`) is used as a Git
  submodule under the MIT license (`emulator/BLACKWALL-LICENSE.txt`).
  `emulator/runtime_port.py` derives a copy of its `tools/renode-original-boot-runtime.py`
  with main-image addresses replaced; that derived file is MIT-licensed as well.
- **Arabic engine and label builder** (`arabic/`, `build_arabic_ui.py`) come from
  [G2-Hardware-Bench](https://github.com/baghdadhost-wq/G2-Hardware-Bench) by the same author.
- **Noto Sans Arabic** is downloaded at build time (SIL Open Font License 1.1) and not stored here.
- Release list and hashes for 2.5.0.14 were cross-checked against
  [evenRealities-webflasher](https://github.com/AM-Guru/evenRealities-webflasher).
