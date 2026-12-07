"""Pinned official G2 firmware releases and every address this project depends on.

Firmware is never stored in this repository. fetch_firmware.py downloads the
official bundle from Even's CDN and refuses anything whose SHA-256 differs.
"""

FONT = {
    # Noto Sans Arabic Regular (unhinted), notofonts.github.io at a fixed commit.
    "url": ("https://raw.githubusercontent.com/notofonts/notofonts.github.io/"
            "4dba672c5e3c703bc97966db0f39995bc5d43b5f/"
            "fonts/NotoSansArabic/unhinted/ttf/NotoSansArabic-Regular.ttf"),
    "sha256": "bd86ca02f087d7f3c3788ba458fb6b73744c7639ed276b8d870dba6def6c40d0",
    "bytes": None,
}

# Labels replaced by build_arabic_ui.py. The first two are searched from the
# start of main; the rest live in the settings/app-name table after label_floor.
LABELS = [
    ("No news available", "لا توجد أخبار"),
    ("Add new sources in the app", "أضف مصادر من التطبيق"),
    ("Teleprompt", "الملقن"), ("QuickNote", "ملاحظة"),
    ("Silent Mode", "الوضع الصامت"), ("Brightness", "السطوع"),
    ("Translate", "ترجمة"), ("Dashboard", "الرئيسية"), ("New note", "ملاحظة جديدة"),
]

VERSIONS = {
    "2.5.0.14": {
        "bundle_url": "https://cdn.evenreal.co/firmware/c012331bc3a6f6842c0a999cf7df27c5.bin",
        "bundle_sha256": "f6a55cd1826634830cf054897c9e8dbfa56705054db7e71bafaef1af608b652e",
        "bundle_bytes": 4591169,
        "boot_sha256": "ecb91896234392e2b98ec80b1ac3ebf4aa27726d3cbed10927edf0b44d83d665",
        "boot_bytes": 149773,
        "main_sha256": "5cb266685333d6dd69f0ca7c5c60b1a8592fe346a3ee8918e1335b8006e79904",
        "main_bytes": 3808084,
        # Font descriptor of the stock UI font, located by its unchanged glyph
        # record table (tools/port_addresses.py reproduces this).
        "font_desc": 0x7C1A6C,
        "label_floor": 0x7CF500,
        # Arabic main built with Pillow 13.0.0 + RAQM and FONT above.
        "arabic_main_sha256": "cd524c227524aced65b1679c12ac5307a33d0cc6753df6816eb14b0b5ade9d71",
        # Language tables (decoded from the IAR-compressed RAM image, see tools/iar_init.py).
        "language": {
            "init_table": (0x798520, 0x798568),
            "decompressor": 0x43A11E,
            "ram_base": 0x20000000,
            "string_table": 0x20003434,
            "id_table": 0x20005A2C,
            "strings": 270,
            "order": ["en", "de", "es", "fr", "it", "ja", "ko", "zh-Hans", "zh-Hant"],
        },
        # Runtime shaping hook: LVGL lv_label_set_text and the allocator it uses
        # (ported from the 2.4.0.24 notification view's setter, 427 callers).
        "runtime": {
            "set_text": 0x4B3426,
            "set_text_prologue": "feb50400",   # push {r1-r7,lr}; movs r4,r0
            "lv_malloc": 0x452ADC,
            "lv_free": 0x452B1C,
        },
        # Guard in LVGL's fmt_txt get_glyph_dsc: a font whose descriptor is NULL
        # (an external resource font that is not loaded) reports "not found", so
        # lv_font_get_glyph_dsc moves on to the fallback chain, which ends at the
        # Arabic-capable UI font. Without it the cmap scan reads from address 0.
        "glyph_dsc_guard": {
            "at": 0x4DC8D6, "expect": "d8f81870",       # ldr.w r7, [r8, #0x18]
            "resume": 0x4DC8DA, "resume_expect": "11004046",
            "not_found": 0x4DC8E8, "not_found_expect": "00204be0",  # movs r0,#0; b epilogue
        },
        # Addresses used by Blackwall's stock-boot runtime, ported from 2.4.0.24.
        "emulator": {
            "main_reset": 0x608C0E,
            "ui_dispatch": 0x44571C,
            "app1_callback": 0x4B97D4,
            "renderer_entry": 0x4439A4,
            "connection_poll": 0x445EA8,
            "connection_gate_fn": 0x500558,
            "connection_gate_ram": 0x200786D8,
            "screen_complete": 0x569C5A,
            "ram_globals": [0x20077FA8, 0x20077248, 0x20073C6C],
            "trim_cache_ram": 0x20077C18,
            # Instruction addresses in Blackwall's board model (board.repl), 2.4.0.24 -> 2.5.0.14.
            # Each was located by a unique relocation-tolerant code window and starts with the
            # same instruction; retentionStorePc was matched by its full 9-instruction sequence.
            "le_encrypt_fixture": {"path": "emulator/fixtures/2.5.0.14-le-encrypt.hex",
                                   "sha256": "06d48c310b927fb2722850c23c70ec1cc9c84bc2eb56850ab4b77d0398a29196"},
            "board_pcs": {
                0x47605A: 0x47763E,
                0x476134: 0x477718,
                0x49668C: 0x497D9C,
                0x581E82: 0x58B282,
                0x501BF2: 0x505D36,
                0x501C1A: 0x505D5E,
                0x50190C: 0x505A50,
                0x501A30: 0x505B74,
                0x501AB0: 0x505BF4,
                0x501676: 0x5057BA,
                0x501684: 0x5057C8,
                0x501D48: 0x505E8C,
                0x4DD1D4: 0x4DF914,
                0x4DD240: 0x4DF980,
                0x484E64: 0x486464,
                0x484E7A: 0x48647A,
                0x4845E6: 0x485BE6,
                0x44AC6C: 0x44ACA0,
                0x483708: 0x484D08,
                0x4E92DC: 0x4ECBAC,
                0x4956E2: 0x496DF2,
                0x44DF60: 0x44DFA8,
                0x44E16E: 0x44E1B6,
            },
        },
    },
    "2.4.0.24": {
        "bundle_url": "https://cdn-az.evenrealities.com/firmware/a0d486afe862a9121657477b98667c95.bin",
        "bundle_sha256": "363198f8d543a5c1181d8a213e9077285cb865700a1885c8dc7c1b9324fd0e05",
        "bundle_bytes": 4482361,
        "boot_sha256": "ecb91896234392e2b98ec80b1ac3ebf4aa27726d3cbed10927edf0b44d83d665",
        "boot_bytes": 149773,
        "main_sha256": "df8cfddf3bd29a8351129a8364a8e0dafb347ffc7bfcbca5b52fdd973a7cce4a",
        "main_bytes": 3700068,
        "font_desc": 0x7A8348,
        "label_floor": 0x7B5500,
        "arabic_main_sha256": "af38f2f2c7707e84f4a2006bd92a61eaed524b699a37666dc369c7af69b4b550",
        "emulator": {
            "main_reset": 0x5FBE3E,
            "ui_dispatch": 0x4456E8,
            "app1_callback": 0x4B7A58,
            "renderer_entry": 0x4439A4,
            "connection_poll": 0x445E74,
            "connection_gate_fn": 0x4FC8E8,
            "connection_gate_ram": 0x2007764C,
            "screen_complete": 0x560F6A,
            "ram_globals": [0x20076F74, 0x200762BC, 0x20072D78],
            "trim_cache_ram": 0x20076C34,
        },
    },
}

LATEST = "2.5.0.14"
MAIN_BASE = 0x438000
