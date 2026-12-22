# Selkeä

`tokens.json` is a copy of `project/tokens.json` in the Selkeä design system,
taken on 2026-12-22 (artifact version `1797980197-1233`). Never edit it here.

To take a newer version: replace the file, run
`python3 scripts/gen_selkea_tokens.py`, update the date and version above, and
read Selkeä's Decisions page from that date on. A changed rule does not show in
the token values: the accent rule of 2026-12-13 left every colour as it was and
only renamed three tokens.

The app uses Selkeä's **compact** density: type 11, 12, 14 and 18 px.

What Selkeä says and the app does is checked in `pyside/tests/test_theme.py`,
`test_labels.py`, `test_labels_fit.py`, `test_menus.py`, `test_shortcuts.py` and
`test_ui_smells.py`.
