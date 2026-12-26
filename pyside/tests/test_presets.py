import json

import pytest

from app.models.captions import CaptionStyle
from app.services.preset_manager import PresetManager


def test_preset_manager_save_and_load(tmp_path):
    preset_file = tmp_path / "custom_presets.json"
    manager = PresetManager(storage_path=preset_file)

    assert manager.list_presets() == []

    style = CaptionStyle(
        font_name="Bangers",
        font_size=72,
        text_color="#00FFCC",
        highlight_color="#FF00FF",
        outline_color="#111111",
        karaoke=True,
        template_id="custom",
    )

    manager.save_preset("Herrasmieshakkerit", style)
    assert "Herrasmieshakkerit" in manager.list_presets()

    # Load back in a new manager instance
    manager2 = PresetManager(storage_path=preset_file)
    loaded_style = manager2.get_preset("Herrasmieshakkerit")
    assert loaded_style is not None
    assert loaded_style.font_name == "Bangers"
    assert loaded_style.font_size == 72
    assert loaded_style.text_color == "#00FFCC"
    assert loaded_style.highlight_color == "#FF00FF"
    assert loaded_style.karaoke is True


def test_preset_manager_delete_preset(tmp_path):
    preset_file = tmp_path / "custom_presets.json"
    manager = PresetManager(storage_path=preset_file)

    style = CaptionStyle(font_name="Roboto", font_size=50)
    manager.save_preset("Show A", style)
    assert len(manager.list_presets()) == 1

    deleted = manager.delete_preset("Show A")
    assert deleted is True
    assert manager.list_presets() == []
    assert manager.get_preset("Show A") is None


def test_preset_manager_default_style(tmp_path):
    preset_file = tmp_path / "custom_presets.json"
    manager = PresetManager(storage_path=preset_file)

    assert manager.get_default_style() is None

    style = CaptionStyle(font_name="Anton", font_size=80)
    manager.save_default_style(style)

    manager2 = PresetManager(storage_path=preset_file)
    default_style = manager2.get_default_style()
    assert default_style is not None
    assert default_style.font_name == "Anton"
    assert default_style.font_size == 80


def test_preset_manager_tolerates_and_preserves_malformed_entries(tmp_path):
    # Regression: a valid-JSON presets file with a wrong-typed field used to
    # raise ValueError out of _load, crashing PresetManager construction.
    preset_file = tmp_path / "custom_presets.json"
    preset_file.write_text(
        json.dumps(
            {
                "presets": {
                    "good": CaptionStyle(font_name="GoodFont").to_dict(),
                    "bad-typed": {"fontSize": "huge"},
                },
                "default_style": {"anchorPct": "high"},
            }
        )
    )

    manager = PresetManager(storage_path=preset_file)
    assert manager.list_presets() == ["good"]
    assert manager.get_default_style() is None

    # Malformed entries survive a save untouched (no silent data loss).
    manager.save_preset("another", CaptionStyle(font_name="OtherFont"))
    raw = json.loads(preset_file.read_text())
    assert raw["presets"]["bad-typed"] == {"fontSize": "huge"}
    assert raw["default_style"] == {"anchorPct": "high"}

    # Re-saving under the same name replaces the malformed entry.
    manager.save_preset("bad-typed", CaptionStyle(font_name="FixedFont"))
    raw = json.loads(preset_file.read_text())
    assert raw["presets"]["bad-typed"]["fontName"] == "FixedFont"

    # Deleting a malformed entry works too.
    manager2 = PresetManager(storage_path=preset_file)
    manager2.save_preset("leftover", CaptionStyle())
    assert manager2.delete_preset("leftover") is True


def test_a_malformed_preset_stays_gone_once_replaced_or_deleted(tmp_path):
    """A kept malformed entry must not come back from the file later."""
    preset_file = tmp_path / "presets.json"
    bad = {"fontSize": "huge"}
    preset_file.write_text(json.dumps({"presets": {"a": bad, "b": bad}}))

    manager = PresetManager(storage_path=preset_file)
    assert manager.delete_preset("a") is True
    manager.save_preset("b", CaptionStyle(font_name="Fixed"))
    assert manager.delete_preset("b") is True

    assert json.loads(preset_file.read_text())["presets"] == {}


DAMAGED = [
    "",
    "{",
    '{"presets": {"mine": {"fontSi',
    "null",
    "[]",
    '"x"',
    "5",
    '{"presets": []}',
    '{"presets": 5}',
    '{"presets": "x"}',
    "[" * 100_000,
    "\xff\xfe\x00",
]


@pytest.mark.parametrize("text", DAMAGED, ids=range(len(DAMAGED)))
def test_a_damaged_presets_file_is_kept_and_does_not_stop_the_app(tmp_path, text):
    file = tmp_path / "presets.json"
    damaged = text.encode("latin-1")
    file.write_bytes(damaged)

    manager = PresetManager(storage_path=file)
    assert manager.list_presets() == []
    assert manager.get_default_style() is None
    assert file.read_bytes() == damaged

    for name in ("one", "two"):
        manager.save_preset(name, CaptionStyle())
    assert PresetManager(storage_path=file).list_presets() == ["one", "two"]
    others = [p for p in tmp_path.iterdir() if p != file]
    assert [p.read_bytes() for p in others] == [damaged]


@pytest.mark.parametrize(
    "odd", [None, 5, "x", [], {"fontSize": None}, {"fontSize": 1e999}]
)
def test_an_entry_of_any_shape_is_kept_as_it_is(tmp_path, odd):
    file = tmp_path / "presets.json"
    good = CaptionStyle(font_name="GoodFont").to_dict()
    file.write_text(json.dumps({"presets": {"good": good, "odd": odd}}))
    manager = PresetManager(storage_path=file)
    assert manager.list_presets() == ["good"]
    manager.save_preset("new", CaptionStyle())
    kept = json.loads(file.read_text())["presets"]
    assert kept["odd"] == odd and set(kept) == {"good", "odd", "new"}


def test_a_save_that_is_cut_short_leaves_the_old_presets(tmp_path, monkeypatch):
    file = tmp_path / "presets.json"
    PresetManager(storage_path=file).save_preset("mine", CaptionStyle())
    before = file.read_bytes()

    def disk_full(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("os.fsync", disk_full)
    PresetManager(storage_path=file).save_preset("another", CaptionStyle())
    assert file.read_bytes() == before
    assert list(tmp_path.iterdir()) == [file]


def test_the_window_says_that_the_presets_could_not_be_read(
    qtbot, tmp_path, monkeypatch
):
    from app.views.main_window import MainWindow

    config = tmp_path / ".config" / "tekstitys"
    config.mkdir(parents=True)
    (config / "presets.json").write_text("[]")
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert "styles" in window.toast.text()
    window.close()
