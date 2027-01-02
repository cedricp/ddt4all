import gettext
import re
import time
from pathlib import Path

import PyQt5.QtWidgets as widgets
import pytest

import ddt4all
import ddt4all.options as options
from ddt4all.ui import theme
from ddt4all.ui.main_window import documentation

LOCALES = Path(ddt4all.__file__).parent / "generated" / "locales"
LANGUAGES = sorted(p.name for p in LOCALES.iterdir() if p.is_dir())


@pytest.mark.parametrize("language", LANGUAGES)
def test_guide_in_every_language(language, monkeypatch):
    translate = gettext.translation("ddt4all", str(LOCALES), languages=[language]).gettext
    monkeypatch.setattr(documentation, "_", translate)

    page = documentation.documentation_html("DDT2000data <2026>")

    assert "DDT2000data &lt;2026&gt;" in page
    assert not re.search(r"%(s|\()", page)
    for button in ("Browse", "Connected mode", "Edition mode", "Scan vehicle", "Read DTC"):
        assert translate(button) in page


def test_no_page_of_the_internet_is_loaded(qapp):
    page = documentation.documentation_html()

    assert re.findall(r'src="(.*?)"', page)
    assert all(source.startswith(":icons/") for source in re.findall(r'src="(.*?)"', page))


def test_text_stays_in_the_middle_of_a_wide_window(qapp):
    view = documentation.DocumentationView()
    view.setAttribute(103)  # WA_DontShowOnScreen
    view.resize(1700, 500)
    view.show()
    assert view.viewport().width() <= documentation.TEXT_WIDTH
    assert view.viewport().x() > 300

    view.resize(500, 500)
    assert view.viewport().x() < 10
    # Qt finishes the layout of a long text a few milliseconds later
    deadline = time.monotonic() + 5
    while view.horizontalScrollBar().maximum() and time.monotonic() < deadline:
        qapp.processEvents()
    assert view.horizontalScrollBar().maximum() == 0


def test_colors_follow_the_theme(qapp, monkeypatch):
    monkeypatch.setattr(options, "dark_mode", False)
    view = documentation.DocumentationView()
    light = view.toHtml()

    monkeypatch.setattr(options, "dark_mode", True)
    theme.notifier.changed.emit()

    assert theme.COLORS["blue"][0] in light
    assert theme.COLORS["blue"][1] in view.toHtml()
    assert isinstance(view, widgets.QTextBrowser)
