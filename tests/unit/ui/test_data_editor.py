"""The editors of the requests, the data, the buttons and the ECU parameters."""

from types import SimpleNamespace

from PyQt5.QtWidgets import QAbstractItemView, QCheckBox, QPushButton
import pytest

from ddt4all.core.ecu.data_item import DataItem
from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_file import EcuFile
from ddt4all.core.ecu.ecu_request import EcuRequest
import ddt4all.options as options
from ddt4all.ui.data_editor.button_editor import ButtonEditor
from ddt4all.ui.data_editor.data_editor import DataEditor
from ddt4all.ui.data_editor.ecu_param_editor import EcuParamEditor
from ddt4all.ui.data_editor.request_editor import RequestEditor


@pytest.fixture
def ecu(monkeypatch):
    monkeypatch.setattr(options, "main_window", SimpleNamespace(screennames=[]), raising=False)
    ecu = EcuFile(None)
    ecu.data["Speed"] = EcuData(None, "Speed")
    request = EcuRequest({"name": "Read", "minbytes": 300, "shiftbytescount": 120, "replybytes": "6101",
                          "manualsend": False, "sentbytes": "2101", "endian": ""}, ecu)
    request.dataitems["Speed"] = DataItem({"firstbyte": 2, "bitoffset": 0, "ref": False, "endian": ""}, "", "Speed")
    ecu.requests["Read"] = request
    return ecu


@pytest.mark.parametrize("editor", [RequestEditor, DataEditor, ButtonEditor, EcuParamEditor])
def test_buttons_are_not_cut(qapp, editor):
    view = editor()
    buttons = view.findChildren(QPushButton)
    assert buttons
    for button in buttons:
        assert button.maximumWidth() >= button.sizeHint().width(), button.text()


def test_read_only_requests_can_be_read(qapp, ecu):
    view = RequestEditor()
    view.set_ecu(ecu)
    view.set_read_only(True)
    view.requesttable.select("Read")

    assert view.sendbyteeditor.inputreq.text() == "2101"
    assert view.receivebyteeditor.table.item(0, 0).text() == "Speed"
    assert view.requesttable.isEnabled() and view.tabs.isEnabled()
    assert view.requesttable.editTriggers() == QAbstractItemView.NoEditTriggers
    assert view.sendbyteeditor.inputreq.isReadOnly()
    assert not view.readonlylabel.isHidden()
    # Also the widgets made by the selection
    assert not view.receivebyteeditor.table.cellWidget(0, 1).isEnabled()
    assert not any(c.isEnabled() for kind in (QPushButton, QCheckBox) for c in view.findChildren(kind))

    view.set_ecu(ecu)
    assert view.readonlylabel.isHidden()
    assert view.sendbyteeditor.button_add.isEnabled() and not view.sendbyteeditor.inputreq.isReadOnly()
    assert view.requesttable.editTriggers() != QAbstractItemView.NoEditTriggers


def test_read_only_data_can_be_read(qapp, ecu):
    view = DataEditor()
    view.set_ecu(ecu)
    view.set_read_only(True)
    view.edititem("Speed")
    assert view.datatable.isEnabled()
    assert not view.typecombo.isEnabled()
    assert view.descpriptioneditor.isReadOnly()

    view.set_ecu(ecu)
    view.edititem("Speed")
    assert view.typecombo.isEnabled()
    assert not view.descpriptioneditor.isReadOnly()


def test_selecting_a_request_does_not_change_it(qapp, ecu):
    view = RequestEditor()
    view.set_ecu(ecu)
    view.requesttable.select("Read")
    assert ecu.requests["Read"].minbytes == 300
    assert ecu.requests["Read"].shiftbytescount == 120


def test_showing_the_parameters_does_not_change_the_ecu(qapp, ecu):
    view = EcuParamEditor()
    view.set_targets(None)
    ecu.ecu_protocol, ecu.ecu_send_id, ecu.ecu_recv_id, ecu.funcaddr = "CAN", "18DAF1DB", "18DADBF1", "7A"
    view.set_ecu(ecu)
    assert (ecu.ecu_send_id, ecu.ecu_recv_id, ecu.funcaddr) == ("18DAF1DB", "18DADBF1", "7A")
    assert view.toolecuidbox.text() == "18DAF1DB"

    kwp = EcuFile(None)
    kwp.ecu_protocol, kwp.kw1, kwp.kw2, kwp.funcaddr = "KWP2000", "", "8F", "10"
    view.set_ecu(kwp)
    assert (kwp.ecu_protocol, kwp.kw1, kwp.kw2, kwp.funcaddr) == ("KWP2000", "", "8F", "10")

    doip = EcuFile(None)
    doip.ecu_protocol = "DOIP"
    view.set_ecu(doip)
    assert doip.ecu_protocol == "DOIP"
