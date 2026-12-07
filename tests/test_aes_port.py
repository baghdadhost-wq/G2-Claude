import re
import unittest
from pathlib import Path

from emulator import aes_derive, aes_port

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "blackwall/models/stock24"


class AesPort(unittest.TestCase):
    def test_blackwall_fixture_is_real_aes(self):
        fx = re.search(r'aesInitializationHex: "([0-9a-f]+)"', (MODEL / "board.repl").read_text()).group(1)
        self.assertEqual(aes_port.verify_fixture(fx), 32)

    def test_25_fixture_is_real_aes_and_extends_24(self):
        fx = (ROOT / "emulator/fixtures/2.5.0.14-le-encrypt.hex").read_text().strip()
        self.assertEqual(aes_port.verify_fixture(fx), 38)

    def test_tampered_reply_rejected(self):
        fx = (ROOT / "emulator/fixtures/2.5.0.14-le-encrypt.hex").read_text().strip()
        bad = fx[:-2] + ("00" if fx[-2:] != "00" else "01")
        with self.assertRaises(ValueError):
            aes_port.verify_fixture(bad)

    def test_port_rewrites_every_constant_once(self):
        strict = (MODEL / "strict.cs").read_bytes()
        self.assertEqual(aes_port.port_model(strict, 32), strict)
        ported = aes_port.port_model(strict, 38)
        for token in (b"CommandsAccepted>=60)return advertisingCommands", b"HasAdvertisingInitializationScenario?65:"):
            self.assertIn(token, ported)

    def test_derivation_patch_applies(self):
        self.assertIn(aes_derive.MARK, aes_derive.patch_model((MODEL / "strict.cs").read_bytes()))


if __name__ == "__main__":
    unittest.main()
