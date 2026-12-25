import json
import logging
from pathlib import Path
from typing import Any

from app import files
from app.models.captions import CaptionStyle

logger = logging.getLogger("tekstitys.presets")


class PresetManager:
    """
    Manages saving and loading custom user style presets (font, color, karaoke, etc.)
    allowing preferences to be stored permanently across shows and sessions.
    """

    def __init__(self, storage_path: Path | str | None = None) -> None:
        if storage_path is not None:
            self.storage_path = Path(storage_path)
        else:
            config_dir = Path.home() / ".config" / "tekstitys"
            legacy_dir = Path.home() / ".config" / "pycapslap"
            if not config_dir.exists() and legacy_dir.exists():
                config_dir = legacy_dir
            else:
                config_dir.mkdir(parents=True, exist_ok=True)
            self.storage_path = config_dir / "presets.json"

        self._presets: dict[str, CaptionStyle] = {}
        self._default_style: CaptionStyle | None = None
        # Entries that are no style, kept verbatim and written back on save so a
        # hand-edit typo is not silently deleted.
        self._skipped_presets: dict[str, Any] = {}
        self._skipped_default_style: Any = None
        # The file is there and could not be read as a whole. It is set aside when
        # something is saved, never written over.
        self.unreadable = False
        self._load()

    def _load(self) -> None:
        if not self.storage_path.exists():
            return
        try:
            data = json.loads(self.storage_path.read_text(encoding="utf-8"))
            presets = data.get("presets", {})
            named = dict(presets.items())
        except (OSError, ValueError, AttributeError, RecursionError) as err:
            logger.warning("Could not read %s: %s", self.storage_path, err)
            self.unreadable = True
            return
        for name, entry in named.items():
            style = self._style(entry)
            if style is None:
                self._skipped_presets[name] = entry
            else:
                self._presets[name] = style
        default = data.get("default_style")
        self._default_style = self._style(default)
        if self._default_style is None:
            self._skipped_default_style = default

    @staticmethod
    def _style(entry: Any) -> CaptionStyle | None:
        """The style, or None for an entry that is none."""
        try:
            return CaptionStyle.from_dict(entry)
        except (TypeError, ValueError, AttributeError, OverflowError):
            return None

    def _save(self) -> None:
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "presets": {
                    # Valid entries win on name collision; skipped entries pass
                    # through byte-identical so no data is lost on save.
                    **self._skipped_presets,
                    **{name: style.to_dict() for name, style in self._presets.items()},
                },
                "default_style": (
                    self._default_style.to_dict()
                    if self._default_style
                    else self._skipped_default_style
                ),
            }
            files.replace(
                self.storage_path, json.dumps(payload, indent=2), self.unreadable
            )
            self.unreadable = False
        except OSError:
            pass

    def list_presets(self) -> list[str]:
        return sorted(self._presets.keys())

    def get_preset(self, name: str) -> CaptionStyle | None:
        style = self._presets.get(name)
        if style:
            # Return a copy to avoid mutation
            return CaptionStyle.from_dict(style.to_dict())
        return None

    def save_preset(self, name: str, style: CaptionStyle) -> None:
        # Clone style
        clone = CaptionStyle.from_dict(style.to_dict())
        clone.template_id = name
        self._presets[name] = clone
        self._skipped_presets.pop(name, None)
        self._save()

    def delete_preset(self, name: str) -> bool:
        removed = name in self._skipped_presets
        self._skipped_presets.pop(name, None)
        if name in self._presets:
            del self._presets[name]
            removed = True
        if removed:
            self._save()
        return removed

    def save_default_style(self, style: CaptionStyle) -> None:
        self._default_style = CaptionStyle.from_dict(style.to_dict())
        self._skipped_default_style = None
        self._save()

    def get_default_style(self) -> CaptionStyle | None:
        if self._default_style:
            return CaptionStyle.from_dict(self._default_style.to_dict())
        return None
