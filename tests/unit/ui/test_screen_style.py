"""The theme of the application (*.qss) must not change the ECU screens."""

from types import SimpleNamespace

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFontMetrics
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
from ddt4all.ui.utils import fitFont, fitLabelFont, jsonFont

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
    holder.scrollarea, holder.auto_fit = area, False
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


def test_labels_with_several_lines_are_not_cut(qapp):
    font = jsonFont({"name": "Arial", "size": 8, "bold": "1"}, 10)
    text = "Tires real circumference"
    metrics = QFontMetrics(font)
    width, line = metrics.width("circumference") + 4, metrics.height()
    # Some fonts have a space between the lines, or a height which is rounded
    two_lines = metrics.boundingRect(0, 0, width, 10000, Qt.TextWordWrap, text).height()
    assert two_lines > line * 1.5
    assert fitLabelFont(font, text, width, two_lines).pixelSize() == font.pixelSize()
    smaller = fitLabelFont(font, text, width, two_lines - 4)
    assert font.pixelSize() * 0.7 - 1 <= smaller.pixelSize() < font.pixelSize()
    # Readable rather than small and cut anyway
    assert fitLabelFont(font, text * 20, width, line).pixelSize() == font.pixelSize()


def test_messages_of_the_buttons(qapp):
    """Each button of a JSON screen shows its own messages, the empty ones are ignored."""
    font = {"name": "Arial", "size": 8}
    buttons = [{"text": text, "uniquename": "%s_%i" % (text, i), "font": font, "messages": messages,
                "rect": {"left": 0, "top": 0, "width": 900, "height": 300}, "send": []}
               for i, (text, messages) in enumerate((("Reset", ["Switch the ignition on", ""]), ("Read", [""]),
                                                     ("Write", ["Sure?"]), ("Stop", [])))]
    panel = widgets.QWidget()
    view = SimpleNamespace(parser="json", panel=panel, uiscale=10, ecurequestsparser=None)
    ParamWidget.drawButtons(view, {"buttons": buttons})
    assert view.button_messages == {"Reset_0": ["Switch the ignition on"], "Write_2": ["Sure?"]}
    assert len(view.button_requests) == 4


@pytest.mark.parametrize("names, expected", [
    (["Session", "", "Read"], ["1003", "2101"]), ([""], []), (["Session", "Nothing", "Read"], [])])
def test_sends_of_a_button_without_request(monkeypatch, names, expected):
    """Like DDT2000, an empty one is skipped. Nothing is sent when a request is unknown."""
    monkeypatch.setattr("ddt4all.ui.parameters.param_widget.time.sleep", lambda delay: None)
    requests = {name: SimpleNamespace(sendbyte_dataitems={}, dataitems={}, get_formatted_sentbytes=lambda sent=sent: [sent])
                for name, sent in (("Session", "1003"), ("Read", "2101"))}
    sent = []
    view = SimpleNamespace(
        button_requests={"Start_0": [{"Delay": "0" if name else "", "RequestName": name} for name in names]},
        button_messages={}, logview=[], logfile=None, inputdict={}, displaydict={}, updateDisplays=lambda: None,
        ecurequestsparser=SimpleNamespace(get_request=requests.get), sendElm=lambda data: sent.append(data) or "")
    ParamWidget.buttonClicked(view, "Start_0")
    assert sent == expected


def test_screen_which_asks_an_unknown_request_first(monkeypatch):
    """Cluster_C1AHS has one: the values of the screen were not read"""
    monkeypatch.setattr("ddt4all.ui.parameters.param_widget.options.auto_refresh", False)
    sent, updated = [], []
    view = SimpleNamespace(
        panel=SimpleNamespace(presend=[{"Delay": "0", "RequestName": name} for name in ("Nothing", "Read")]),
        allow_parameters_update=True, startDiagnosticSession=lambda: None, logview=[], infobox=None,
        ecurequestsparser=SimpleNamespace(requests={"Read": SimpleNamespace(sentbytes="2101")}),
        getRequest=lambda requests, name: requests.get(name), displaydict={"Values": None},
        sendElm=lambda data, auto: sent.append(data), updateDisplay=lambda name, inputs: updated.append(name))
    ParamWidget.updateDisplays(view)
    assert (sent, updated) == (["2101"], ["Values"])
    assert len(view.logview) == 1


def test_null_characters_are_hidden_but_kept_in_the_fields():
    """Linux draws a box for each of them, but a field without them would send other bytes."""
    texts = {}
    label = SimpleNamespace(setText=lambda text: texts.update(label=text), resetDefaultStyle=lambda: None)
    field = SimpleNamespace(setText=lambda text: texts.update(field=text))
    data = SimpleNamespace(name="VIN", unit="", getDisplayValue=lambda *args: "VF1" + chr(0) * 2)
    request = SimpleNamespace(manualsend=False, sentbytes="2181", dataitems={"VIN": SimpleNamespace(name="VIN")},
                              ecu_file=SimpleNamespace(endianness="Big"))
    view = SimpleNamespace(
        displaydict={"Read": SimpleNamespace(request=request, data=[SimpleNamespace(widget=label, data=data)])},
        inputdict={"Write": SimpleNamespace(datadict={"VIN": SimpleNamespace(is_combo=False, widget=field)})},
        sendElm=lambda *args: "", updatelog=False, logfile=None, recorddict={})
    ParamWidget.updateDisplay(view, "Read", True)
    assert texts == {"label": "VF1 ", "field": "VF1" + chr(0) * 2}
