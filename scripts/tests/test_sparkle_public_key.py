"""The public key in Info.plist is derived from the private key in the repository
secret, so the key that signs an update and the key the app checks can never drift
(a drifted key makes every update fail). The derivation must agree with a real
Ed25519 implementation for any key, not just the ones tried by hand."""

import base64
import os
import sys
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import sparkle_public_key as spk  # noqa: E402


def real_public(seed: bytes) -> bytes:
    key = Ed25519PrivateKey.from_private_bytes(seed)
    return key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )


class DerivationTests(unittest.TestCase):
    def test_rfc8032_vector(self):
        seed = bytes.fromhex(
            "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
        )
        expected = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
        out = spk.public_key(base64.b64encode(seed).decode())
        self.assertEqual(base64.b64decode(out).hex(), expected)

    def test_agrees_with_a_real_ed25519_for_many_keys(self):
        for _ in range(20):
            seed = os.urandom(32)
            self.assertEqual(
                base64.b64decode(spk.public_key(base64.b64encode(seed).decode())),
                real_public(seed),
            )

    def test_accepts_exactly_the_formats_sparkles_signer_accepts(self):
        seed = os.urandom(32)
        pub = real_public(seed)
        for raw in (seed, seed + pub + pub):
            with self.subTest(length=len(raw)):
                out = spk.public_key(base64.b64encode(raw).decode())
                self.assertEqual(base64.b64decode(out), pub)

    def test_rejects_what_sign_update_would_reject(self):
        # Sparkle 2.6.4 (common_cli/secret.swift) takes 32 or 96 bytes. A 64-byte
        # key would build a configured app that then fails to sign its update.
        seed = os.urandom(32)
        bad_length = base64.b64encode(seed + real_public(seed)).decode()
        with self.assertRaises(SystemExit):
            spk.public_key(bad_length)

    def test_rejects_anything_else(self):
        for bad in ("", "not base64!", base64.b64encode(b"x" * 31).decode()):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                spk.public_key(bad)


if __name__ == "__main__":
    unittest.main()
