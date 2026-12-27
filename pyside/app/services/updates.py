"""Update checks through Sparkle, in the macOS bundle only.

The release workflow puts Sparkle.framework in Contents/Frameworks and
SUFeedURL / SUPublicEDKey in Info.plist. Anywhere else (a dev checkout, Linux,
a bundle built before the signing key existed) none of that is present and this
module does nothing: `available()` is False and the menu item stays hidden.

Sparkle shows its own windows and does the download, signature check and
install. This module only loads it and asks for a check.
"""

from __future__ import annotations

import logging
import plistlib
import sys
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("tekstitys.updates")

# The mark on a test version in the feed (scripts/sparkle_appcast.py). Sparkle passes
# over a marked version unless the app names its mark.
TEST_CHANNEL = "test"
TEST_KEY = "updates/testVersions"


def test_versions() -> bool:
    """Whether the person wants test versions too. Anything unclear is a no."""
    from PySide6.QtCore import QSettings

    return str(QSettings().value(TEST_KEY, "")).lower() == "true"


def set_test_versions(on: bool) -> None:
    from PySide6.QtCore import QSettings

    QSettings().setValue(TEST_KEY, bool(on))


def _allowed_channels() -> list[str]:
    return [TEST_CHANNEL] if test_versions() else []


def configured(info: dict) -> bool:
    """Both Sparkle keys present: one without the other cannot verify an update."""
    return bool(info.get("SUFeedURL")) and bool(info.get("SUPublicEDKey"))


def _frozen_bundle() -> Path | None:
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return None
    # Tekstitys.app/Contents/MacOS/Tekstitys
    return Path(sys.executable).resolve().parents[2]


def _load_sparkle(framework: Path) -> Any:
    import objc

    objc.loadBundle("Sparkle", {}, bundle_path=str(framework))
    return objc.lookUpClass("SPUStandardUpdaterController")


_delegate_class: Any = None


def _channel_delegate(channels: Callable[[], list[str]]) -> Any:
    """The object Sparkle asks, at every check, which marked versions to offer."""
    global _delegate_class
    import objc

    if _delegate_class is None:  # an Objective-C class can be made only once
        NSSet = objc.lookUpClass("NSSet")

        class TekstitysUpdaterDelegate(objc.lookUpClass("NSObject")):
            def allowedChannelsForUpdater_(self, _updater):
                return NSSet.setWithArray_(self.channels())

        _delegate_class = TekstitysUpdaterDelegate
    delegate = _delegate_class.alloc().init()
    delegate.channels = channels
    return delegate


class Updater:
    def __init__(
        self,
        bundle: Path | None = None,
        loader: Callable[[Path], Any] = _load_sparkle,
        delegate: Callable[[Callable[[], list[str]]], Any] = _channel_delegate,
    ) -> None:
        self._framework: Path | None = None
        self._loader = loader
        self._make_delegate = delegate
        self._delegate: Any = None  # Sparkle does not keep it alive
        self._controller: Any = None
        if bundle is None:
            return
        framework = bundle / "Contents/Frameworks/Sparkle.framework"
        try:
            info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
        except (OSError, plistlib.InvalidFileException):
            return
        if framework.is_dir() and configured(info):
            self._framework = framework

    def available(self) -> bool:
        return self._framework is not None

    def start(self) -> None:
        """Load Sparkle and let it check on its own schedule. Safe to repeat."""
        if self._controller is not None or self._framework is None:
            return
        try:
            cls = self._loader(self._framework)
            try:
                self._delegate = self._make_delegate(_allowed_channels)
            except Exception:
                logger.exception("Test versions are off; releases are still offered")
            self._controller = (
                cls.alloc().initWithStartingUpdater_updaterDelegate_userDriverDelegate_(
                    True, self._delegate, None
                )
            )
        except Exception:
            logger.exception("Sparkle could not start; update checks are off")
            self._framework = None

    def check(self) -> None:
        """Check now and show the result, as the menu item promises."""
        self.start()
        if self._controller is not None:
            self._controller.checkForUpdates_(None)

    def automatic(self) -> bool | None:
        """Whether Sparkle checks on its own; None where this copy has no Sparkle."""
        self.start()
        if self._controller is None:
            return None
        return bool(self._controller.updater().automaticallyChecksForUpdates())

    def set_automatic(self, on: bool) -> None:
        """Sparkle keeps the choice itself."""
        self.start()
        if self._controller is not None:
            self._controller.updater().setAutomaticallyChecksForUpdates_(on)


def smoke(
    bundle: Path | None = None,
    loader: Callable[[Path], Any] = _load_sparkle,
    delegate: Callable[[Callable[[], list[str]]], Any] = _channel_delegate,
) -> str:
    """Release check (`Tekstitys --updates-smoke`): Sparkle is in the app and loads
    with the app's signature. A framework the build dropped, or one macOS refuses
    to load, would leave everyone on their version for good, unnoticed."""
    bundle = bundle or _frozen_bundle()
    if bundle is None:
        raise RuntimeError("not a packaged macOS app")
    framework = bundle / "Contents/Frameworks/Sparkle.framework"
    if not framework.is_dir():
        raise RuntimeError(f"Sparkle.framework is not in the app ({framework})")
    try:
        loader(framework)
    except Exception as error:
        raise RuntimeError(f"Sparkle does not load: {error}") from error
    for channels in ([], [TEST_CHANNEL]):
        # Through the Objective-C runtime, which is how Sparkle asks.
        answer = delegate(lambda: channels).performSelector_withObject_(
            "allowedChannelsForUpdater:", None
        )
        if sorted(map(str, answer)) != channels:
            raise RuntimeError(f"The choice of test versions is not heard: {answer}")
    info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    if configured(info):
        return "Sparkle loads; update keys in Info.plist"
    return "Sparkle loads; no update key (updates off)"


_shared: Updater | None = None


def shared() -> Updater:
    global _shared
    if _shared is None:
        _shared = Updater(_frozen_bundle())
    return _shared
