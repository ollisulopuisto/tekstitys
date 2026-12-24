from PySide6.QtGui import QColor, QImage

from app.views.thumbnail_panel import ThumbnailPanel, compose


def _frame(width=540, height=960):
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor("#336699"))
    return image


def test_title_is_drawn_over_the_frame(qtbot):
    frame = _frame()
    plain = compose(frame, "")
    titled = compose(frame, "Kuinka huolissanne")

    assert plain == frame.convertToFormat(QImage.Format.Format_ARGB32)
    assert titled != plain
    assert titled.size() == frame.size()


def test_the_title_has_the_styles_colours_and_its_lines_go_downwards(qtbot):
    from app.models.captions import CaptionStyle

    style = CaptionStyle(
        text_color="#ff0000", outline_color="#0000ff", glow_effect=False
    )
    image = compose(_frame(), "Kuinka huolissanne olette tästä kaikesta", style)
    colours = {
        QColor(image.pixel(x, y)).name()
        for x in range(0, image.width())
        for y in range(image.height() // 2, image.height())
    }
    assert "#ff0000" in colours, "no text"
    assert "#0000ff" in colours, "no outline"

    def rows(title):
        titled = compose(_frame(), title, style)
        return [
            y
            for y in range(titled.height())
            if any(
                QColor(titled.pixel(x, y)).name() == "#ff0000"
                for x in range(0, titled.width(), 2)
            )
        ]

    one, two = rows("Kuinka"), rows("Kuinka huolissanne olette tästä kaikesta")
    # Two lines take more room, centred on the same place.
    assert two[-1] - two[0] > 1.6 * (one[-1] - one[0])
    middle = (one[0] + one[-1]) / 2
    assert abs((two[0] + two[-1]) / 2 - middle) < (one[-1] - one[0]) / 2


def test_blank_title_leaves_the_frame_alone(qtbot):
    frame = _frame()
    assert compose(frame, "   ") == frame.convertToFormat(QImage.Format.Format_ARGB32)


def test_preview_follows_the_title_field(qtbot):
    panel = ThumbnailPanel()
    qtbot.addWidget(panel)
    panel.show()
    assert not panel.save_btn.isEnabled()

    panel.set_frame(_frame())
    assert panel.save_btn.isEnabled()
    first = panel.preview.pixmap().toImage()

    panel.title_edit.setText("Otsikko")
    assert panel.preview.pixmap().toImage() != first
    assert panel.rendered().size() == _frame().size()


def test_another_frame_replaces_the_one_shown(qtbot):
    panel = ThumbnailPanel()
    qtbot.addWidget(panel)
    panel.show()
    for colour in ("#336699", "#993366"):
        frame = _frame()
        frame.fill(QColor(colour))
        panel.set_frame(frame)
        shown = panel.preview.pixmap().toImage()
        assert shown.pixelColor(shown.rect().center()).name() == colour
