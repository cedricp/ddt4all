"""Plugin dialogs must open with their buttons disabled when the ECU is unreachable."""

from importlib import import_module
from unittest.mock import MagicMock

import PyQt5.QtWidgets as widgets
import pytest

import ddt4all.options as options

PLUGINS = [
    ("ab90_reset", "Virginizer"),
    ("card_programming", "CardProg"),
    ("clio3_eps_reset", "Virginizer"),
    ("clio4_eps_reset", "Virginizer"),
    ("laguna2_uch_reset", "Virginizer"),
    ("laguna3_uch_reset", "Virginizer"),
    ("megane2_uch_reset", "Virginizer"),
    ("megane3_ab_reset", "Virginizer"),
    ("megane3_eps_reset", "Virginizer"),
    ("megane3_uch_reset", "Virginizer"),
    ("rsat4_reset", "Virginizer"),
    ("zoe_waterpump_counter_reset", "Virginizer"),
]


@pytest.mark.parametrize(
    "connected, responding",
    [pytest.param(False, True, id="init-failed"), pytest.param(True, False, id="no-answer")],
)
@pytest.mark.parametrize("module_name, class_name", PLUGINS)
def test_dialog_is_inert_when_connection_fails(
        qapp, mocker, module_name, class_name, connected, responding):
    module = import_module("ddt4all.plugins." + module_name)
    ecu = MagicMock()
    ecu.connect_to_hardware.return_value = connected
    ecu.is_responding.return_value = responding
    mocker.patch.object(module, "EcuFile", return_value=ecu)
    mocker.patch.object(options, "main_window", MagicMock(), create=True)
    mocker.patch.object(options, "elm", MagicMock())
    mocker.patch.object(options, "simulation_mode", False)
    mocker.patch.object(options, "debug", options.debug)

    dialog = getattr(module, class_name)()

    buttons = dialog.findChildren(widgets.QPushButton)
    assert buttons
    assert not any(button.isEnabled() for button in buttons)
    options.main_window.logview.append.assert_called_once()
    options.elm.request.assert_not_called()
    options.elm.start_session_iso.assert_not_called()
    options.elm.start_session_can.assert_not_called()
    for request in ecu.requests.__getitem__.return_value, ecu.get_request.return_value:
        request.send_request.assert_not_called()
