"""The publish dialog offers what the portal has, and keeps what was typed."""

from types import SimpleNamespace

import pytest

from app.views import portal_dialog

SERIES = [
    {"title": "Podi", "episodes": [{"title": "Jakso 1"}, {"title": "Jakso 2"}]},
    {"title": "Uutiset", "episodes": [{"title": "Maanantai"}]},
]


@pytest.fixture
def dialog(qtbot, monkeypatch):
    monkeypatch.setattr(
        portal_dialog, "Portal", lambda *a, **k: SimpleNamespace(series=lambda: SERIES)
    )
    d = portal_dialog.PublishDialog(
        SimpleNamespace(url="u", token="t"), video_path="", label="", episode=""
    )
    qtbot.addWidget(d)
    return d


def items(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def test_the_portals_series_are_offered_once(dialog):
    assert items(dialog.series) == ["Podi", "Uutiset"]
    dialog.load_series()
    assert items(dialog.series) == ["Podi", "Uutiset"]


def test_the_episodes_are_the_chosen_series(dialog):
    dialog.series.setEditText("podi ")  # any case, a stray space
    assert items(dialog.episode) == ["Jakso 1", "Jakso 2"]
    dialog.series.setEditText("Uutiset")
    assert items(dialog.episode) == ["Maanantai"]
    dialog.series.setEditText("Uusi sarja")
    assert items(dialog.episode) == []


def test_loading_again_keeps_what_was_typed(dialog):
    dialog.series.setEditText("Podi")
    dialog.episode.setEditText("Jakso 3")
    dialog.load_series()
    values = dialog.values()
    assert (values["series"], values["episode"]) == ("Podi", "Jakso 3")
    assert items(dialog.episode) == ["Jakso 1", "Jakso 2"]


def test_the_episodes_come_when_the_portal_answers_later(dialog):
    """The series was typed while the portal was away."""
    dialog._series = []
    dialog.series.setEditText("Uutiset")
    assert items(dialog.episode) == []
    dialog.load_series()
    assert items(dialog.episode) == ["Maanantai"]
