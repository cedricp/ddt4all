"""Tests for the J2534 tile of the connection dialog (no driver or hardware needed)."""

from types import SimpleNamespace

import PyQt5.QtWidgets as widgets
import pytest

from ddt4all.core.j2534.j2534_device import J2534Error
import ddt4all.options as options
from ddt4all.ui.main_window import j2534_tile


class Dialog(j2534_tile.J2534TileMixin, widgets.QDialog):
    """Only what the mixin needs from MainWindowOptions."""

    def __init__(self):
        super().__init__()
        layout = widgets.QHBoxLayout()
        self.setLayout(layout)
        self.listview = widgets.QListWidget(self)
        self.obdlinkspeedcombo = widgets.QComboBox(self)
        self.speedcombo = widgets.QComboBox(self)
        self.wifiinput = widgets.QLineEdit(self)
        self.usbbutton = widgets.QPushButton(self)
        self.usbbutton.setCheckable(True)
        self.usbbutton.setChecked(True)
        self.ports = {}
        self.portcount = 1
        self.adapter = "STD_USB"
        self.scans = 0
        self.rescans = 0
        self._init_j2534_tile(layout)

    def _start_j2534_scan(self):  # no background thread in the tests
        self.scans += 1

    def rescan_ports(self):
        self.rescans += 1

    def labels(self):
        return [self.listview.item(i).text() for i in range(self.listview.count())]


@pytest.fixture(autouse=True)
def english(monkeypatch):
    monkeypatch.setattr(j2534_tile, "_", lambda text: text)
    monkeypatch.setattr(options, "last_error", "")


@pytest.fixture
def dialog(qtbot):
    dlg = Dialog()
    qtbot.addWidget(dlg)
    return dlg


def entry(name, status, **extra):
    return dict({"name": name, "vendor": "", "dll": name + ".dll", "iso15765": True,
                 "status": status, "message": ""}, **extra)


@pytest.mark.parametrize("platform, hidden", [("win32", False), ("linux", True), ("darwin", True)])
def test_tile_is_shown_on_windows_only(qtbot, monkeypatch, platform, hidden):
    monkeypatch.setattr(j2534_tile, "sys", SimpleNamespace(platform=platform))
    dlg = Dialog()
    qtbot.addWidget(dlg)
    assert dlg.j2534button.isHidden() is hidden


def test_click_selects_the_adapter_and_scans(dialog):
    dialog.j2534button.click()
    assert dialog.adapter == "J2534"
    assert dialog._j2534_active()
    assert not dialog.usbbutton.isChecked()
    assert not dialog.speedcombo.isEnabled()
    dialog.j2534button.click()  # a second click refreshes and keeps the tile selected
    assert dialog._j2534_active()
    assert dialog.scans == 2


def test_choosing_another_tile_restores_the_serial_list(dialog):
    dialog.j2534button.click()
    dialog.usbbutton.setChecked(True)
    assert not dialog._j2534_active()
    assert dialog.rescans == 1
    dialog._on_j2534_found([entry("late", "online")])  # a late scan result is ignored
    assert dialog.labels() == []


def test_connected_devices_are_listed_first_and_selected(dialog):
    dialog.j2534button.click()
    dialog._on_j2534_found([
        entry("Broken", "error", message="DLL not found"),
        entry("GD101", "offline"),
        entry("OpenPort 2.0", "online", vendor="Tactrix"),
    ])
    assert dialog.labels() == [
        "OpenPort 2.0 [Tactrix] - connected",
        "GD101 - not detected",
        "Broken - driver error: DLL not found",
    ]
    selected = dialog.listview.currentItem().text()
    assert dialog.ports[selected] == ("OpenPort 2.0.dll", "J2534 - OpenPort 2.0", "J2534", "online")


def test_driver_without_can_support_is_not_selected(dialog):
    dialog.j2534button.click()
    dialog._on_j2534_found([entry("KlineOnly", "online", iso15765=False), entry("Can", "offline")])
    assert dialog.listview.currentItem().text() == "Can - not detected"


def test_no_driver_shows_a_hint(dialog):
    dialog.j2534button.click()
    dialog._on_j2534_found([])
    assert dialog.ports == {}
    assert "No J2534 drivers found" in dialog.labels()[0]


# ---- "ELM benchmark" button ---------------------------------------------------------

class FakeLib:
    def __init__(self, fail_on=()):
        self.fail_on = fail_on
        self.closed = False

    def _run(self, name, result=None):
        if name in self.fail_on:
            raise J2534Error(name + " failed")
        return result

    def open(self):
        self._run("open")

    def read_vbatt_mv(self):
        return self._run("vbatt", 12400)

    def connect(self, protocol, flags, baud):
        return self._run("connect", 1)

    def disconnect(self, channel):
        pass

    def close(self):
        self.closed = True


@pytest.mark.parametrize("fail_on, result, closed", [
    ((), True, True),
    (("vbatt",), True, True),  # not every interface can read the voltage
    (("connect",), False, True),
    (("open",), False, False),
])
def test_checker(mocker, monkeypatch, fail_on, result, closed):
    lib = FakeLib(fail_on)
    monkeypatch.setattr(j2534_tile, "J2534Lib", lambda path: lib)
    assert j2534_tile.j2534_checker("x.dll", 38400, "J2534", mocker.Mock(), mocker.Mock()) is result
    assert lib.closed is closed
    assert bool(options.last_error) is not result
