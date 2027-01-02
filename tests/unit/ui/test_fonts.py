"""The fonts of the ECU screens are the ones of Windows, other systems do not have them all."""

import PyQt5.QtGui as gui
import pytest

import ddt4all.ui.fonts as fonts

WINDOWS = ["MS Sans Serif", "Microsoft Sans Serif", "Arial", "Courier New", "Times New Roman", "Calibri"]
MACOS = ["Arial", "Courier New", "Helvetica", "Microsoft Sans Serif", "Times New Roman"]
LINUX = ["DejaVu Sans", "DejaVu Sans Mono", "Liberation Sans [Ascender]", "Liberation Mono", "Liberation Serif"]
MINIMAL = ["DejaVu Sans"]


@pytest.fixture
def installed(qapp, monkeypatch):
    def install(names):
        monkeypatch.setattr(fonts.gui.QFontDatabase, "families", lambda self: names)
        fonts.available_fonts.cache_clear()
        fonts.screen_font.cache_clear()
    yield install
    fonts.available_fonts.cache_clear()
    fonts.screen_font.cache_clear()


@pytest.mark.parametrize("system, name, expected", [
    (WINDOWS, "Ms Sans Serif", "Microsoft Sans Serif"),
    (WINDOWS, "arial", "Arial"),
    (WINDOWS, "Calibri", "Calibri"),
    (MACOS, "MS Sans Serif", "Microsoft Sans Serif"),
    (MACOS, "Calibri", "Arial"),
    (MACOS, "Courier", "Courier New"),
    (LINUX, "MS Sans Serif", "Liberation Sans"),
    (LINUX, "Arial", "Liberation Sans"),
    (LINUX, "Courier New", "Liberation Mono"),
    (LINUX, "Times New Roman", "Liberation Serif"),
    (LINUX, "@Arial Unicode MS", "Liberation Sans"),
    (LINUX, "", "Liberation Sans"),
    (MINIMAL, "Arial", "DejaVu Sans"),
])
def test_an_installed_font_is_used(installed, system, name, expected):
    installed(system)
    family, factor = fonts.screen_font(name)
    assert family == expected
    # Small without a screen: the characters of its only font are very wide
    assert 0.4 < factor <= 1


def test_without_any_known_font(installed):
    installed([])
    assert fonts.screen_font("Arial")[0] == gui.QFontDatabase.systemFont(gui.QFontDatabase.GeneralFont).family()


def test_wider_fonts_are_reduced(installed, monkeypatch):
    class Wide:
        def __init__(self, font):
            pass

        def horizontalAdvance(self, text):
            return len(text) * 100 * 0.574 * 1.25

    monkeypatch.setattr(fonts.gui, "QFontMetricsF", Wide)
    installed(MINIMAL)
    assert fonts.screen_font("Arial") == ("DejaVu Sans", pytest.approx(0.8))
    installed(WINDOWS)
    assert fonts.screen_font("Arial") == ("Arial", 1.0)
