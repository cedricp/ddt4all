"""The DoIP vehicle and the address of the tester in the connection window."""
import pytest

pytest.importorskip("PyQt5.QtWidgets")

import ddt4all.options as options  # noqa: E402
import ddt4all.ui.main_window.main_window_options as dialogs  # noqa: E402


@pytest.fixture
def dialog(mocker, monkeypatch, qapp):
    for name in ("doip_target_ip", "doip_target_port", "doip_timeout", "doip_vehicle_announcement",
                 "doip_auto_reconnect", "doip_preset", "doip_tester_address"):
        monkeypatch.setattr(options, name, getattr(options, name))
    monkeypatch.setattr(options, "configuration", dict(options.configuration))
    mocker.patch.object(options, "save_config")
    mocker.patch.object(dialogs.MainWindowOptions, "rescan_ports")
    mocker.patch.object(dialogs.elm, "detect_usb_device")
    dialog = dialogs.MainWindowOptions(qapp)
    dialog.timer.stop()
    yield dialog
    dialog.deleteLater()


def texts(dialog):
    return [dialog.listview.item(row).text() for row in range(dialog.listview.count())]


def test_vehicle_found_later_replaces_its_line_and_keeps_the_selection(dialog):
    serial = ("COM3", "Serial", "n/a", "online")
    vehicle = ("169.254.1.7:13400", "DoIP Device - 169.254.1.7:13400", "DoIP", "offline")
    dialog._on_ports_found([serial, vehicle])
    dialog.listview.setCurrentRow(1)

    found = (vehicle[0], "DoIP Device - VF1TEST0000000000", "DoIP", "online")
    dialog._on_ports_found([serial, found])  # as many ports as before

    assert texts(dialog) == ["COM3[Serial]", "169.254.1.7:13400[DoIP Device - VF1TEST0000000000]"]
    assert dialog.listview.currentRow() == 1


def test_values_of_the_window_are_used_without_saving(dialog):
    dialog.doip_testerinput.setText("e81")
    dialog.doip_timeoutinput.setValue(7)
    dialog.apply_doip_config()
    assert options.configuration["doip_tester_address"] == "0E81"
    assert options.configuration["doip_timeout"] == 7


@pytest.mark.parametrize("address", ["", "0D00", "1000", "xyz"])
def test_address_which_is_not_the_one_of_a_tester_is_not_used(dialog, address):
    options.configuration["doip_tester_address"] = "0E80"
    dialog.doip_testerinput.setText(address)
    dialog.apply_doip_config()
    assert options.configuration["doip_tester_address"] == "0E80"
