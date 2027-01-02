"""Edition of the screens (issue 1942) and Ctrl+C in the terminal (issue 1945)."""

import copy
import gc
import signal
from types import SimpleNamespace
import weakref

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
from PyQt5.QtTest import QTest
import PyQt5.QtWidgets as widgets
import pytest

from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_request import EcuRequest
from ddt4all.main import quit_on_ctrl_c
import ddt4all.options as options
from ddt4all.ui.main_window.utils import set_theme_style
from ddt4all.ui.parameters import param_widget
from ddt4all.ui.parameters.param_widget import ParamWidget

FONT = {"name": "Arial", "size": 10, "bold": False, "italic": False}
COLORS = {"color": "rgb(200,200,200)", "fontcolor": "rgb(0,0,0)", "font": FONT}


def box(left, top):
    return {"left": left, "top": top, "width": 1000, "height": 300}


SCREEN = {
    "width": 6000, "height": 4000, "color": "rgb(0,0,30)", "presend": [],
    "labels": [dict(COLORS, text="Same", bbox=box(0, 0), alignment="2"),
               dict(COLORS, text="Same", bbox=box(0, 1000), alignment="2")],
    "displays": [dict(COLORS, text="Data", request="R", width=500, rect=box(2000, 0))],
    "inputs": [dict(COLORS, text="Data", request="R", width=500, rect=box(2000, 1000))],
    "buttons": [dict(COLORS, text=text, uniquename=text + "_%i" % i, rect=box(4000, 1000 * i), messages=[text],
                     send=[{"Delay": 0, "RequestName": text}]) for i, text in enumerate(("One", "Two"))]}


@pytest.fixture
def editor(qapp, monkeypatch):
    monkeypatch.setattr(options, "simulation_mode", True)
    monkeypatch.setattr(options, "mode_edit", True, raising=False)
    monkeypatch.setattr(ParamWidget, "updateDisplays", lambda self, update_inputs=False: None)
    monkeypatch.setattr(ParamWidget, "initXML", lambda self: None)
    monkeypatch.setattr(ParamWidget, "initELM", lambda self: None, raising=False)
    area = widgets.QScrollArea()
    widget = ParamWidget.__new__(ParamWidget)
    widgets.QWidget.__init__(widget, area)
    ecu = SimpleNamespace(endianness="Big", data={"Data": EcuData({}, "Data")})
    ecu.requests = {"R": EcuRequest({"name": "R", "sentbytes": "2101", "receivebyte_dataitems": {"Data": {"firstbyte": 3}}}, ecu)}
    screens = {"S": copy.deepcopy(SCREEN)}
    for name, value in dict(
            layout=widgets.QVBoxLayout(widget), panel=None, uiscale=10, auto_fit=False, parser="json", timer=core.QTimer(widget),
            scrollarea=area, ecurequestsparser=ecu, xmlscreen=screens, layoutdict={"screens": screens},
            currentwidget=None, movingwidgets=[], sliding=False, logview=widgets.QTextEdit(area)).items():
        setattr(widget, name, value)
    area.setWidget(widget)
    area.resize(900, 700)
    area.show()
    widget.init("S")
    qapp.processEvents()
    yield widget
    area.close()
    # Now, and not when Python collects it during another test
    area.deleteLater()
    qapp.sendPostedEvents(None, core.QEvent.DeferredDelete)


def elements(editor):
    return [child for child in editor.panel.findChildren(widgets.QWidget) if getattr(child, "jsondata", None)]


def element(editor, section, index):
    data = editor.layoutdict["screens"]["S"][section][index]
    return next(child for child in elements(editor) if child.jsondata is data)


def mouse(monkeypatch, editor, widget, kind, pos=(0, 0), button=core.Qt.LeftButton, buttons=core.Qt.LeftButton,
          modifiers=core.Qt.NoModifier):
    monkeypatch.setattr(widgets.QApplication, "widgetAt", lambda point: widget)
    point = core.QPointF(*pos)
    event = gui.QMouseEvent(kind, point, point, button, buttons, modifiers)
    getattr(editor, {core.QEvent.MouseButtonPress: "mousePressEvent", core.QEvent.MouseMove: "mouseMoveEvent",
                     core.QEvent.MouseButtonRelease: "mouseReleaseEvent"}[kind])(event)


def choose(qapp, monkeypatch, editor, widget, text):
    """Use the menu of the right button on an element, in an event received by this element"""
    monkeypatch.setattr(param_widget.widgets.QMenu, "exec_", lambda menu, pos: next(
        (action for action in menu.actions() if action.text() == text), None))
    monkeypatch.setattr(widgets.QApplication, "widgetAt", lambda point: widget)
    QTest.mouseClick(widget, core.Qt.RightButton)
    for _ in range(3):
        qapp.processEvents()
        qapp.sendPostedEvents(None, core.QEvent.DeferredDelete)


def test_element_does_not_follow_the_mouse_once_released(monkeypatch, editor):
    label = element(editor, "labels", 0)
    start = label.pos()
    mouse(monkeypatch, editor, label, core.QEvent.MouseButtonPress, (10, 10))
    mouse(monkeypatch, editor, label, core.QEvent.MouseMove, (30, 40), core.Qt.NoButton)
    assert label.pos() - start == core.QPoint(20, 30)
    mouse(monkeypatch, editor, label, core.QEvent.MouseButtonRelease, (30, 40), buttons=core.Qt.NoButton)
    mouse(monkeypatch, editor, label, core.QEvent.MouseMove, (200, 200), core.Qt.NoButton, core.Qt.NoButton)
    assert label.pos() - start == core.QPoint(20, 30)


def test_selection(monkeypatch, editor):
    first, second = element(editor, "labels", 0), element(editor, "labels", 1)
    press = core.QEvent.MouseButtonPress
    mouse(monkeypatch, editor, first, press)
    mouse(monkeypatch, editor, second, press)
    assert editor.movingwidgets == [second]
    mouse(monkeypatch, editor, first, press, modifiers=core.Qt.ControlModifier)
    assert editor.movingwidgets == [second, first]
    mouse(monkeypatch, editor, second, press)
    assert editor.movingwidgets == [second, first]  # to move both
    mouse(monkeypatch, editor, editor.panel, press)
    assert editor.movingwidgets == []


@pytest.mark.parametrize("section", ["labels", "displays", "inputs", "buttons"])
def test_remove_the_chosen_element(qapp, monkeypatch, editor, section):
    content = editor.layoutdict["screens"]["S"]
    removed, count = content[section][-1], len(elements(editor))
    choose(qapp, monkeypatch, editor, element(editor, section, -1), options.translator("ddt4all")("Remove element"))
    assert all(other is not removed for other in content[section])
    assert len(content[section]) == len(SCREEN[section]) - 1
    assert len(elements(editor)) == count - 1


def test_buttons_still_work_after_one_is_removed(qapp, monkeypatch, editor):
    choose(qapp, monkeypatch, editor, element(editor, "buttons", 0), options.translator("ddt4all")("Remove element"))
    assert editor.button_requests == {"Two_1": [{"Delay": 0, "RequestName": "Two"}]}
    assert editor.button_messages == {"Two_1": ["Two"]}


def test_rename_and_color(qapp, monkeypatch, editor):
    _ = options.translator("ddt4all")
    monkeypatch.setattr(widgets.QInputDialog, "getText", lambda *args, **kwargs: ("New", True))
    choose(qapp, monkeypatch, editor, element(editor, "labels", 1), _("Rename label"))
    assert [label["text"] for label in editor.layoutdict["screens"]["S"]["labels"]] == ["Same", "New"]

    def get_color(*args):
        # Opened once the click is finished, or the dialog acts as if the button was still pressed
        assert widgets.QApplication.mouseButtons() == core.Qt.NoButton
        return gui.QColor(1, 2, 3)

    monkeypatch.setattr(widgets.QColorDialog, "getColor", get_color)
    choose(qapp, monkeypatch, editor, element(editor, "labels", 1), _("Change color"))
    assert editor.layoutdict["screens"]["S"]["labels"][1]["color"] == "rgb(1,2,3)"
    assert "rgb(1,2,3)" in element(editor, "labels", 1).styleSheet()


def test_each_new_button_has_its_name(qapp, monkeypatch, editor):
    for _ in range(2):
        choose(qapp, monkeypatch, editor, editor.panel, options.translator("ddt4all")("Add button"))
    names = [button["uniquename"] for button in editor.layoutdict["screens"]["S"]["buttons"]]
    assert names == ["One_0", "Two_1", "Newbutton_0", "Newbutton_1"]


def test_closed_screens_are_deleted_before_the_theme_changes(qapp, monkeypatch):
    monkeypatch.setattr(options, "dark_mode", options.dark_mode)
    palette = qapp.palette()
    gc.disable()  # only the collection of set_theme_style
    closed = widgets.QWidget()
    closed.itself = closed
    reference = weakref.ref(closed)
    del closed
    alive = []
    try:
        set_theme_style(SimpleNamespace(setStyleSheet=lambda style: alive.append(reference())), "light")
    finally:
        gc.enable()
        qapp.setPalette(palette)
    assert alive == [None]


def test_ctrl_c_closes_the_windows(qapp):
    previous = signal.getsignal(signal.SIGINT)
    window = widgets.QWidget()
    window.show()
    try:
        timer = quit_on_ctrl_c(qapp)
        signal.raise_signal(signal.SIGINT)
        for _ in range(3):
            qapp.processEvents()
        assert not window.isVisible()
        timer.stop()
    finally:
        signal.signal(signal.SIGINT, previous)
