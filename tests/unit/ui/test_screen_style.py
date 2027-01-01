"""The theme of the application (*.qss) must not change the ECU screens."""

from types import SimpleNamespace

import PyQt5.QtWidgets as widgets
import pytest

from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_request import EcuRequest
from ddt4all.ui.displaymod.button_request import ButtonRequest
from ddt4all.ui.displaymod.display_widget import DisplayWidget
from ddt4all.ui.displaymod.input_widget import InputWidget
from ddt4all.ui.displaymod.label_widget import LabelWidget
from ddt4all.ui.displaymod.screen_widget import SCREEN_MARGIN, ScreenWidget
from ddt4all.ui.fonts import screen_font
from ddt4all.ui.parameters.param_widget import ParamWidget
from ddt4all.ui.utils import fitFont, jsonFont

THEME = """QWidget { color: #010203; background-color: #040506; font-family: "Courier New"; font-size: 30pt; }
QLineEdit, QComboBox, QPushButton { border: 9px solid #ff00ff; padding: 9px; min-width: 300px; }"""
RECT = {"left": 0, "top": 0, "width": 2000, "height": 300}
COMMON = {"color": "rgb(10,20,30)", "fontcolor": "rgb(200,210,220)", "request": "R", "width": 1000,
          "font": {"name": "Arial", "size": 10.0, "bold": "1", "italic": "1"}}


def draw(name):
    ecu = SimpleNamespace(endianness="Big", data={
        "Text": EcuData({}, "Text"), "List": EcuData({"lists": {"1": "one"}}, "List")})
    request = EcuRequest({"name": "R", "sentbytes": "21", "receivebyte_dataitems": {"Text": {"firstbyte": 1}}}, ecu)
    ecu.requests = {"R": request}
    content = dict(COMMON, rect=dict(RECT), bbox=dict(RECT), alignment="0", messages=[], uniquename="b_0", text="Text")
    if name == "label":
        widget = LabelWidget(None, 10)
        widget.initJson(content)
    elif name == "button":
        widget = ButtonRequest(None, 10, ecu, 0)
        widget.initJson(content)
    elif name == "display":
        widget = DisplayWidget(None, 10, ecu)
        widget.initJson(content, {})
    else:
        widget = InputWidget(None, 10, ecu)
        widget.initJson(dict(content, text=name), {})
        if name == "Text":
            # As after a value was read
            widget.editwidget.setStyleSheet("background-color: white;color: black")
    return widget


@pytest.mark.parametrize("name", ["label", "button", "display", "Text", "List"])
def test_theme_does_not_change_the_screens(qapp, name):
    # Arial, or the font used instead of it
    arial = jsonFont({"name": "Arial", "size": 10.0}, 10)
    expected = (arial.family(), arial.pixelSize(), True, True)
    previous = qapp.styleSheet()
    try:
        images = []
        for theme in ("QWidget { color: #000000; }", THEME):
            qapp.setStyleSheet(theme)
            widget = draw(name)
            images.append(widget.grab().toImage())
            for child in [widget] + widget.findChildren((widgets.QLabel, widgets.QLineEdit, widgets.QComboBox)):
                if isinstance(child, (DisplayWidget, InputWidget)):
                    continue
                child.ensurePolished()
                font = child.font()
                assert (font.family(), font.pixelSize(), font.bold(), font.italic()) == expected
        assert images[0] == images[1]
    finally:
        qapp.setStyleSheet(previous)


@pytest.mark.parametrize("scale, size", [(8, 20), (12, 13), (20, 8)])
def test_font_follows_the_zoom(qapp, scale, size):
    family, factor = screen_font("Ms Sans Serif")
    font = jsonFont({"name": "Ms Sans Serif", "size": 8.0}, scale)
    assert font.family() == family
    assert font.pixelSize() == pytest.approx(size * factor, abs=1)


def test_font_is_reduced_in_low_boxes(qapp):
    font = jsonFont({"name": "Arial", "size": 10.0}, 10)
    size = font.pixelSize()
    smallest = int(size * 0.7)
    assert fitFont(font, 100).pixelSize() == size
    assert smallest <= fitFont(font, size - 2).pixelSize() < size
    assert fitFont(font, 1).pixelSize() == smallest


def test_screens_do_not_become_wider(qapp):
    """Each opened screen was 50 pixels wider than the previous one."""
    area = widgets.QScrollArea()
    area.resize(600, 400)
    holder = widgets.QWidget()
    holder.scrollarea = area
    widths = []
    for content in (9000, 2000, 2000, 9000):
        screen = {"width": content, "height": 1000, "color": "rgb(0,0,0)", "presend": []}
        holder.panel = ScreenWidget(holder, 10)
        holder.panel.initJson(screen)
        holder.resize(holder.panel.content_width + SCREEN_MARGIN, 150)
        ParamWidget.fit_width(holder)
        widths.append(holder.width())
        assert screen["width"] == content
    full = area.maximumViewportSize().width()
    assert widths == [950, full, full, 950]
