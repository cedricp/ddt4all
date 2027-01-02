"""The ECU screens follow the width of the window."""

import copy
from types import SimpleNamespace
import xml.dom.minidom

import PyQt5.QtCore as core
from PyQt5.QtTest import QTest
import PyQt5.QtWidgets as widgets
import pytest

from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_request import EcuRequest
import ddt4all.options as options
from ddt4all.ui.main_window.main_widget import ScreenArea
from ddt4all.ui.parameters.param_widget import ParamWidget
from ddt4all.ui.utils import MAX_FITTED_SCALE, MIN_FITTED_SCALE, fitted_scale, screen_size

FONT = {"name": "Arial", "size": 10, "bold": False, "italic": False}
COLORS = {"color": "rgb(200,200,200)", "fontcolor": "rgb(0,0,0)", "font": FONT}


def box(left, top):
    return {"left": left, "top": top, "width": 3000, "height": 300}


SCREEN = {
    "width": 12000, "height": 6000, "color": "rgb(0,0,30)", "presend": [],
    "labels": [dict(COLORS, text="Title", bbox=box(0, 0), alignment="2")],
    "displays": [dict(COLORS, text="Text", request="R", width=1500, rect=box(0, 1000))],
    "inputs": [dict(COLORS, text="Text", request="R", width=1500, rect=box(4000, 1000)),
               dict(COLORS, text="List", request="R", width=1500, rect=box(4000, 2000))],
    "buttons": [dict(COLORS, text="Send", uniquename="Send_0", rect=box(8000, 1000), messages=[], send=[])]}


@pytest.fixture
def screen(qapp, monkeypatch):
    monkeypatch.setattr(options, "simulation_mode", True)
    monkeypatch.setattr(options, "mode_edit", False, raising=False)
    monkeypatch.setattr(options, "auto_refresh", False)
    monkeypatch.setattr(options, "refreshrate", 60000)
    monkeypatch.setattr(options, "main_window", None)
    monkeypatch.setattr(ParamWidget, "initXML", lambda self: None)
    monkeypatch.setattr(ParamWidget, "startDiagnosticSession", lambda self, sds="": None)
    area = ScreenArea()
    widget = ParamWidget(area, "", "0", "", widgets.QTextEdit(area), None, 0)
    widget.tester_timer.stop()
    widget.sent = []
    monkeypatch.setattr(widget, "sendElm", lambda command, auto=False, force=False: widget.sent.append(command) or "61 01 41 42")
    ecu = SimpleNamespace(endianness="Big", data={
        "Text": EcuData({"bitscount": 16, "bytesascii": True}, "Text"),
        "List": EcuData({"lists": {"1": "one", "2": "two"}}, "List")})
    ecu.requests = {"R": EcuRequest({"name": "R", "sentbytes": "2101", "receivebyte_dataitems": {
        "Text": {"firstbyte": 3}, "List": {"firstbyte": 3}}}, ecu)}
    widget.ecurequestsparser = ecu
    widget.parser = "json"
    widget.xmlscreen = {"S": copy.deepcopy(SCREEN)}
    area.resize(1000, 700)
    area.setWidget(widget)
    area.show()
    widget.init("S")
    qapp.processEvents()
    yield widget
    widget.fit_timer.stop()
    widget.timer.stop()
    area.close()
    area.deleteLater()
    qapp.sendPostedEvents(None, core.QEvent.DeferredDelete)


def field(widget, index):
    return widget.inputdict["R"].data[index].widget


def value(widget):
    return widget.displaydict["R"].data[0].widget


def resize(widget, width, height=700):
    widget.scrollarea.resize(width, height)
    QTest.qWait(widget.fit_timer.interval() + 100)


def test_the_whole_width_is_visible(screen):
    for width in (850, 1000, 1300):
        resize(screen, width)
        assert MIN_FITTED_SCALE < screen.uiscale < MAX_FITTED_SCALE
        assert screen.scrollarea.horizontalScrollBar().maximum() == 0
        # And all of it is used
        assert screen.panel.content_width > 0.9 * width - 60


def test_limits():
    assert fitted_scale(12000, 100, 200, 500, 15) == MAX_FITTED_SCALE
    assert fitted_scale(12000, 100, 9000, 500, 15) == MIN_FITTED_SCALE
    assert fitted_scale(12000, 100, 1000, 500, 15) == 12
    # Room for the vertical scroll bar of a long screen
    assert fitted_scale(12000, 12000, 1015, 500, 15) == 12


def test_nothing_is_sent_nor_lost(screen):
    field(screen, 0).setText("typed")
    field(screen, 1).setCurrentIndex(1)
    shown, style = value(screen).text(), value(screen).styleSheet()
    assert shown.strip()
    content = copy.deepcopy(screen.xmlscreen)
    screen.timer.start(60000)
    del screen.sent[:]

    for change in (lambda: resize(screen, 1300), screen.zoomin_page, screen.zoomout_page):
        old_panel, old_scale = screen.panel, screen.uiscale
        change()
        assert screen.panel is not old_panel and screen.uiscale != old_scale
        assert field(screen, 0).text() == "typed"
        assert field(screen, 1).currentText() == "two"
        assert (value(screen).text(), value(screen).styleSheet()) == (shown, style)
        assert screen.timer.isActive()  # the automatic refresh continues
    assert screen.sent == []
    assert screen.xmlscreen == content


def test_zoom_of_the_user_is_kept(screen):
    screen.zoomout_page()
    scale = screen.uiscale
    assert scale == int(scale)
    resize(screen, 1400)
    assert screen.uiscale == scale
    screen.set_auto_fit(True)
    assert screen.uiscale < scale


def test_not_while_a_response_is_awaited(screen):
    scale = screen.uiscale
    screen.reconnecting = True
    resize(screen, 1300)
    assert screen.uiscale == scale
    screen.reconnecting = False
    QTest.qWait(screen.fit_timer.interval() + 100)
    assert screen.uiscale < scale


def test_elements_outside_of_the_screen():
    screen = copy.deepcopy(SCREEN)
    assert screen_size(screen) == (12000, 6000)
    screen["buttons"][0]["rect"]["left"] = 10000
    assert screen_size(screen) == (13000, 6000)
    # A mistake of the file must not make the rest tiny
    screen["buttons"][0]["rect"]["left"] = 900000
    assert screen_size(screen) == (12000, 6000)

    node = xml.dom.minidom.parseString(
        '<Screen Width="12000" Height="6000"><Button><Rectangle Left="10000" Top="0" Width="3000" Height="300"/>'
        '</Button></Screen>').documentElement
    assert screen_size(node) == (13000, 6000)
