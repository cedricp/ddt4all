from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QPalette
import pytest

from ddt4all.ui.main_window.utils import (
    set_theme_style,
    isWritable,
    scan_color,
    set_socket_timeout,
)

import ddt4all.options as options
_ = options.translator('ddt4all')

@pytest.fixture(autouse=True)
def keep_user_config(monkeypatch):
    """The theme and the timeout are saved: do not change the config.json of the developer."""
    monkeypatch.setattr(options, "save_config", lambda: None)
    monkeypatch.setattr(options, "configuration", dict(options.configuration))
    monkeypatch.setattr(options, "dark_mode", options.dark_mode)


def contrast(first, second):
    def luminance(color):
        channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in color.getRgbF()[:3]]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize("system", ["#202020", "#f0f0f0"])
@pytest.mark.parametrize("theme", [Qt.Checked, Qt.Unchecked])
def test_theme_is_readable_whatever_the_system_mode(qapp, theme, system):
    previous, style = qapp.palette(), qapp.styleSheet()
    try:
        qapp.setPalette(QPalette(QColor(system)))
        set_theme_style(qapp, theme)
        palette = qapp.palette()
        for text, background in (("WindowText", "Window"), ("Text", "Base"), ("Text", "AlternateBase"),
                                 ("ButtonText", "Button"), ("HighlightedText", "Highlight"),
                                 ("ToolTipText", "ToolTipBase")):
            colors = [palette.color(getattr(QPalette, role)) for role in (text, background)]
            assert contrast(*colors) >= 4.5, (text, background)
        # The background of the lists of the dark theme is a gradient, this is its lightest color
        background = QColor("#646464") if theme else palette.color(QPalette.Base)
        for kind in ("xml", "json", "approximate"):
            assert contrast(scan_color(kind), background) >= (2.5 if theme else 4.5), kind
        assert (palette.color(QPalette.Window).lightness() < 128) == bool(theme)
    finally:
        qapp.setStyleSheet(style)
        qapp.setPalette(previous)


class TestIsWritable:
    def test_isWritable_on_writatable_dir(self):
        assert isWritable(".")

    def test_isWritable_on_missing_dir(self):
        assert not isWritable("/missing/directory")

class TestSetSocketTimeout:
    def test_set_stocket_timeout_on(self):
        set_socket_timeout(Qt.Checked)

    def test_set_stocket_timeout_off(self):
        set_socket_timeout(Qt.Unchecked)

