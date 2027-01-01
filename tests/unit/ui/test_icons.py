"""Icons, standard buttons and sizes of the windows."""

from pathlib import Path
import re

from PyQt5.QtCore import QFile
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtWidgets import QMessageBox, QTableWidget
import pytest

import ddt4all.generated.resources_rc  # noqa: F401
import ddt4all.options as options
from ddt4all.ui.data_editor.view_helpers import init_table
import ddt4all.ui.main_window.icons_paths as icons
from ddt4all.ui.main_window.utils import ButtonTranslator
from ddt4all.ui.theme import DARK_PALETTE, LIGHT_PALETTE

SOURCES = Path(icons.__file__).resolve().parents[2]


def luminance(color):
    channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in QColor(color).getRgbF()[:3]]
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def test_icons_of_the_code_exist():
    used = set()
    for path in SOURCES.rglob("*.py"):
        if path.name != "resources_rc.py":
            used |= set(re.findall(r'"(:/?icons/[^"\\]+)', path.read_text(encoding="utf-8")))
    assert len(used) > 20
    assert [icon for icon in sorted(used) if not QFile.exists(icon)] == []


@pytest.mark.parametrize("light, dark", [
    (icons.ICON_AUTOREFRESH, icons.ICON_AUTOREFRESH_B), (icons.ICON_FIND, icons.ICON_FIND_B),
    (icons.ICON_SCAN, icons.ICON_SCAN_B)])
def test_icons_are_visible_on_the_background_of_each_theme(light, dark):
    for icon, palette in ((light, LIGHT_PALETTE), (dark, DARK_PALETTE)):
        image = QImage(icon)
        assert image.pixelColor(0, 0).alpha() == 0  # no square around the icon
        back = luminance(palette["Button"])
        drawn = visible = 0
        for x in range(image.width()):
            for y in range(image.height()):
                color = image.pixelColor(x, y)
                if color.alpha() > 200:
                    values = sorted((luminance(color), back))
                    drawn += 1
                    visible += (values[1] + 0.05) / (values[0] + 0.05) >= 3
        assert drawn and visible / drawn > 0.5


@pytest.mark.parametrize("lang, yes, cancel", [("fr", "Oui", "Annuler"), ("pt", "Sim", "Cancelar"), ("nl", "Ja", "Annuleren")])
def test_standard_buttons_are_translated(qapp, monkeypatch, lang, yes, cancel):
    monkeypatch.setattr(options, "_current_translation", options._current_translation)
    options.translator("ddt4all", lang)
    translator = ButtonTranslator()
    qapp.installTranslator(translator)
    try:
        box = QMessageBox()
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel | QMessageBox.Retry)
        texts = [box.button(b).text().replace("&", "") for b in (QMessageBox.Yes, QMessageBox.Cancel, QMessageBox.Retry)]
    finally:
        qapp.removeTranslator(translator)
    assert texts == [yes, cancel, "Retry"]


def test_headers_are_not_cut(qapp):
    table = QTableWidget()
    init_table(table, ["Name", "A very long translated title of a column", "x"], 0)
    header = table.horizontalHeader()
    assert table.columnWidth(1) >= header.sectionSizeHint(1) > 100
