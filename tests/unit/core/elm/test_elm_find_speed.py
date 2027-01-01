"""Automatic choice of the speed of the port."""

import pytest

import ddt4all.core.elm.elm as elm_module
import ddt4all.options as options


class FakePort:
    portType = 0
    speed = 115200
    opened = []

    def __init__(self, name, speed, adapter):
        self.settings = {"baudrate": speed}
        self.hdr = object()
        self.rate, self.asked, self.garbage = speed, 0, False
        FakePort.opened.append(self)

    def change_rate(self, rate):
        if rate == 57600:
            raise ValueError("unsupported")
        self.rate = rate

    def clear_input(self):
        pass

    def write(self, data):
        self.asked += 1
        self.answer = "TIMEOUT"
        if self.rate == self.speed:
            self.answer = "?\n>" if self.garbage else "ATI\nELM327 v1.4b\n\n>"
        self.garbage = self.rate != self.speed

    def expect(self, pattern, time_out=1):
        return self.answer

    def close(self):
        self.hdr = None


@pytest.fixture
def port(monkeypatch):
    monkeypatch.setattr(elm_module, "Port", FakePort)
    monkeypatch.setattr(FakePort, "opened", [])
    return FakePort


@pytest.mark.parametrize("speed, tries", [(38400, 1), (115200, 4), (9600, 6)])
def test_speed_is_found(port, monkeypatch, speed, tries):
    monkeypatch.setattr(port, "speed", speed)
    found, opened = elm_module.find_speed("COM3", [38400, 57600, 115200, 9600], "OBDLINK")
    assert (found, opened.settings["baudrate"], opened.asked) == (speed, speed, tries)
    assert opened.hdr is not None and port.opened == [opened]


def test_port_is_closed_if_nothing_answers(port, monkeypatch):
    monkeypatch.setattr(port, "speed", None)
    assert elm_module.find_speed("COM3", [38400, 115200], "STD_USB") == (None, None)
    assert port.opened[0].hdr is None


def test_wifi_has_no_speed(port, monkeypatch):
    monkeypatch.setattr(port, "portType", 1)
    speed, opened = elm_module.find_speed("192.168.0.10:35000", [38400, 115200], "STD_WIFI")
    # Some adapters refuse a second connection just after the first one
    assert speed == 38400 and opened.hdr is not None and opened.asked == 0


def test_automatic_speed_in_the_options(qapp, mocker, monkeypatch):
    import ddt4all.ui.main_window.main_window_options as dialogs
    mocker.patch.object(options, "save_config")
    mocker.patch.object(dialogs.MainWindowOptions, "rescan_ports")
    monkeypatch.setitem(options.configuration, "device_settings", {"elm327_COM3": {"baudrate": 230400}})
    dialog = dialogs.MainWindowOptions(qapp)
    dialog.timer.stop()

    dialog.usb()
    assert dialog.speedcombo.currentIndex() == 0
    assert dialog.port_speed("COM3") == 230400  # worked the last time
    assert dialog.port_speed("COM4") == 38400
    dialog.obdlink()
    assert dialog.port_speed("COM3") == 115200
    dialog.speedcombo.setCurrentText("57600")
    assert dialog.port_speed("COM3") == 57600
    dialog.usb()
    assert dialog.port_speed("COM4") == 38400
