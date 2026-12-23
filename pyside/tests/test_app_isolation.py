"""A process has one Qt application, and its kind is set by whoever makes it
first. A test that ran the command line made one without widgets, and the next
test to open a window took the whole run down with it."""

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication


def test_every_test_starts_with_an_application_that_can_show_widgets():
    # No qapp fixture here on purpose: this is what a test gets without asking.
    assert isinstance(QCoreApplication.instance(), QApplication)
