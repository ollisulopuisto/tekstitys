"""Keep, change, read and remove a secret in the Mac's real Keychain.

For CI (macos-tests.yml). The app's own tests use a stand-in, so that they
never touch the Keychain of whoever runs them."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pyside"))

from app.services.secret_store import Keychain

NAME = "ci/smoke"

store = Keychain()
store.write(NAME, "")
assert store.read(NAME) == ""
try:
    for value in ("first", "sää 🔑"):
        store.write(NAME, value)
        assert store.read(NAME) == value, value
finally:
    store.write(NAME, "")
assert store.read(NAME) == ""
print("The Keychain keeps, changes, gives and removes a secret")
