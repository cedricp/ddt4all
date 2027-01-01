"""The ECU command dialog must not send anything when its input is not valid."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import PyQt5.QtWidgets as widgets
import pytest

from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_request import EcuRequest
from ddt4all.ui.parameters.ecu_command import EcuCommand, _


@pytest.fixture
def dialog(qapp, mocker):
    mocker.patch.object(widgets.QMessageBox, "exec_")
    ecu_file = SimpleNamespace(data={"X": EcuData({"scaled": True}, "X")}, endianness="Big")
    request = EcuRequest({"name": "R", "sentbytes": "3B0112", "sendbyte_dataitems": {"X": {"firstbyte": 3}}}, ecu_file)
    paramview = MagicMock()
    paramview.sendElm.return_value = "7B 01"
    dlg = EcuCommand(paramview, SimpleNamespace(requests={"R": request}), {"Default": "10C0"})
    dlg.current_request = request
    dlg.com_table.setRowCount(1)
    dlg.com_table.setItem(0, 0, widgets.QTableWidgetItem("X"))
    return dlg


@pytest.mark.parametrize("value", [None, "300", "abc"])
def test_invalid_input_sends_nothing(dialog, value):
    if value is not None:
        dialog.com_table.setItem(0, 1, widgets.QTableWidgetItem(value))
    dialog.execute()
    dialog.paramview.sendElm.assert_not_called()
    dialog.recompute()
    assert dialog.isotp_frame_edit.text() == _("Missing or invalid input data")


def test_valid_input_is_sent_after_the_session(dialog):
    dialog.com_table.setItem(0, 1, widgets.QTableWidgetItem("150"))
    dialog.execute()
    assert [call[0][0] for call in dialog.paramview.sendElm.call_args_list] == ["10C0", "3B 01 96"]
