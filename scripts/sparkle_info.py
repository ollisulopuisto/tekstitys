"""The Info.plist keys that turn Sparkle on (read by pyside/tekstitys.spec)."""

import base64
import binascii


def sparkle_info(feed_url: str, public_key: str) -> dict:
    """All three keys, or none. Sparkle 2 refuses every update it cannot check
    against a key, so without one the app is built without the feature; a key that
    is not 32 bytes of base64 would refuse every update, so it stops the build."""
    public_key = public_key.strip()
    if not public_key:
        return {}
    try:
        raw = base64.b64decode(public_key, validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != 32:
        raise SystemExit("SPARKLE_PUBLIC_KEY must be a base64 Ed25519 public key")
    return {
        "SUFeedURL": feed_url,
        "SUPublicEDKey": public_key,
        # No "check automatically?" question at first launch.
        "SUEnableAutomaticChecks": True,
    }
