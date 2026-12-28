"""Selkeä's motion: short cues that show what changed, never decoration.

Every animation in the app is started by `play`, so none can forget the system's
reduced motion. Durations and curves are Selkeä's tokens."""

from __future__ import annotations

import logging
import sys
from typing import Callable

import shiboken6
from PySide6.QtCore import QEasingCurve, QObject, QPointF, QVariantAnimation
from PySide6.QtWidgets import QApplication, QStyle

from app.selkea_tokens import DURATION, EASING

logger = logging.getLogger(__name__)


def system_reduces_motion() -> bool:
    """Whether the person has asked the system for less motion."""
    if sys.platform == "darwin":
        try:
            import objc

            workspace = objc.lookUpClass("NSWorkspace").sharedWorkspace()
            return bool(workspace.accessibilityDisplayShouldReduceMotion())
        except Exception:
            logger.warning("Could not ask about reduced motion", exc_info=True)
    hint = QStyle.StyleHint.SH_Widget_Animation_Duration
    return QApplication.style().styleHint(hint) == 0


def reduced() -> bool:
    """Asked each time, so a change in System Settings shows at once."""
    return system_reduces_motion()


def _curve(name: str) -> QEasingCurve:
    x1, y1, x2, y2 = EASING[name]
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1, 1))
    return curve


def _let_go(animation: QVariantAnimation) -> None:
    """Drop the animation's callbacks, which hold its owner.

    They go while the owner is in use: freed as the animation is deleted, they
    could take the owner along, and it its child again. Safe twice, since `done`
    may have ended the animation already."""
    for signal in (animation.valueChanged, animation.finished):
        try:
            signal.disconnect()
        except RuntimeError:  # nothing left to disconnect
            pass


def end(animation: QVariantAnimation | None) -> None:
    """Stop what `play` returned, where it is. One that has finished is gone."""
    if animation is not None and shiboken6.isValid(animation):
        _let_go(animation)
        animation.stop()
        animation.deleteLater()


def play(
    owner: QObject,
    duration: str,
    easing: str,
    step: Callable[[float], object],
    done: Callable[[], object] = lambda: None,
    *,
    still: bool = False,
) -> QVariantAnimation | None:
    """Call `step` with 0 to 1 over the time named `duration`, then `done`. With
    reduced motion, or when it is to be `still`, the end is there at once.

    Give what this returns to `end` to stop it early: `done` is then not called."""
    if still or reduced():
        step(1.0)
        done()
        return None
    animation = QVariantAnimation(owner)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setDuration(DURATION[duration])
    animation.setEasingCurve(_curve(easing))
    animation.valueChanged.connect(step)
    animation.finished.connect(done)
    # One that finishes is one nobody ends: without this it stays a child of its
    # owner, holding the callbacks that hold the owner. Freed once `done` is in.
    animation.finished.connect(animation.deleteLater)
    animation.finished.connect(lambda: _let_go(animation))
    animation.start()
    return animation
