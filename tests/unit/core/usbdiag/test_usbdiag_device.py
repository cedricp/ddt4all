"""USB-DIAG3 in its native mode, with a simulated box and ECU (issue 1979)."""
import pytest

from ddt4all.core.elm import elm as elm_mod
from ddt4all.core.j2534.j2534_device import J2534Error
from ddt4all.core.usbdiag import usbdiag_device as usbdiag
import ddt4all.options as options

ECU = {'idTx': '7E0', 'idRx': '7E8', 'ecuname': 'Sim32', 'brp': '0'}
ECU_29BIT = {'idTx': '18DA51F1', 'idRx': '18DAF151', 'ecuname': 'TdB29', 'brp': '0'}
LONG = bytes(i % 251 for i in range(600))
FIRMWARE = """<devices>
<d name="USB-DIAG2"><vid>0DAA</vid><pid>104F</pid>
<Download name="CAN"><Bytes type="code" at="0000">FFFF</Bytes></Download></d>
<d name="USB-DIAG3"><vid>0DAA</vid><pid>109A</pid>
<Download name="CONFIG"><Bytes type="code" at="0000">EEEE</Bytes></Download>
<Download name="CAN"><Bytes type="code" at="0000">0102</Bytes><Bytes type="code" at="0300">
03 04</Bytes></Download></d></devices>"""


class Box:
    """USB pipes of a box, with one ECU at 500 kbit/s on its first CAN bus."""

    def __init__(self):
        self.opened = self.plugged = True
        self.memory, self.registers = {}, {}
        self.starting = 2       # requests refused while the firmware starts
        self.listening, self.frames, self.sent = None, [], []
        self.block_size, self.separation, self.waits = 0, 0, 0
        self.replies = {bytes.fromhex("10C0"): bytes.fromhex("50C0"), bytes.fromhex("21FE"): bytes.fromhex("7F2112"),
                        b"\x21\xA0": b"\x61\xA0" + LONG}
        self.request = self.reply = b""
        self.length = self.allowed = 0
        self.delays = []

    def open(self):
        self.opened = True

    def close(self):
        self.opened = False

    def reset(self, endpoint):
        pass

    def control(self, request, value, index, data):
        if request == usbdiag.LOAD_MEMORY:
            self.memory[value] = data
        else:
            if self.starting:
                self.starting -= 1
                raise OSError("stalled")
            assert (request, index) == (0xB0, 4)
            self.registers[value] = data

    def write(self, endpoint, data):
        if not self.plugged:
            raise OSError("unplugged")
        assert endpoint == 0x04 and len(data) % 16 == 0 and len(data) <= 512
        self.answer = bytearray(data)
        for start in range(0, len(data), 16):
            record = self.answer[start:start + 16]
            self.receptions = sum(self.answer[i] == 0x09 for i in range(start, len(data), 16))
            record[1] = self.execute(record)
            self.answer[start:start + 16] = record
            if record[1] != 0x7F:
                break

    def read(self, endpoint, length, timeout):
        assert endpoint == 0x82 and length == len(self.answer)
        return bytes(self.answer)

    def execute(self, record):
        if record[0] == 0x02:
            if self.registers[0x3F] + self.registers[0x4F] != b"\x40\x1C":
                return 0x81
            self.sent.append((bytes(record[3:7]), record[7]))
            self.hear(bytes(record[8:16]))
        elif record[0] == 0x07:
            self.listening, self.frames = bytes(record[3:8]), []
        elif record[0] == 0x09:
            if not self.frames:
                return 0x82
            frame = self.frames.pop(0)
            if len(frame) < record[7]:
                return 0x83
            record[7], record[8:16] = len(frame), frame.ljust(8, b"\0")
        elif record[0] == 0x11:
            self.delays.append(record[2] << 8 | record[3])
        return 0x7F

    def hear(self, frame):
        kind = frame[0] >> 4
        if kind == 0:
            self.respond(frame[1:1 + frame[0]])
        elif kind == 1:
            self.length, self.request = (frame[0] & 15) << 8 | frame[1], frame[2:]
            self.flow()
        elif kind == 2:
            assert frame[0] & 15 == (len(self.request) + 1) // 7 & 15
            self.request += frame[1:]
            self.allowed -= 1
            if len(self.request) >= self.length:
                self.respond(self.request[:self.length])
            elif self.allowed == 0:
                self.flow()
        elif kind == 3:
            self.send_segments(frame[1])

    def flow(self):
        self.allowed = self.block_size
        self.frames += [b"\x31\x00\x00"] * self.waits + [bytes([0x30, self.block_size, self.separation])]

    def respond(self, request):
        self.last_request = request
        self.reply = self.replies.get(request, b"\x7B" + request[1:2] if request[0] == 0x3B else b"")
        if 0 < len(self.reply) < 8:
            self.frames.append(bytes([len(self.reply)]) + self.reply)
        elif self.reply:
            self.frames.append(bytes([0x10 | len(self.reply) >> 8, len(self.reply) & 255]) + self.reply[:6])
            self.reply, self.sequence = self.reply[6:], 0

    def send_segments(self, block_size):
        count = block_size or (len(self.reply) + 6) // 7
        # The real box holds one frame only: the same block must already wait for all of them
        assert count <= self.receptions
        for _ in range(count):
            self.sequence = self.sequence + 1 & 15
            self.frames.append(bytes([0x20 | self.sequence]) + self.reply[:7])
            self.reply = self.reply[7:]


@pytest.fixture
def folder(monkeypatch, tmp_path):
    monkeypatch.setattr(usbdiag, "firmware_folders", lambda: [tmp_path])
    (tmp_path / "DevDiagFirmware.xml").write_text(FIRMWARE)
    return tmp_path


@pytest.fixture
def box(monkeypatch, folder):
    for name, value in (("simulation_mode", False), ("cantimeout", 0), ("log", ""), ("last_error", ""),
                        ("elm_failed", False), ("port_speed", 38400), ("port", usbdiag.PORT)):
        monkeypatch.setattr(options, name, value)
    monkeypatch.setattr(usbdiag, "_", lambda text: text)
    monkeypatch.setattr(usbdiag.time, "sleep", lambda seconds: None)
    fake, library = Box(), usbdiag.UsbDiag3Lib
    monkeypatch.setattr(usbdiag, "UsbDiag3Lib", lambda: library(fake))
    return fake


@pytest.fixture
def device(monkeypatch, box):
    device = usbdiag.UsbDiag3Device(usbdiag.PORT, 38400, "DERLEK")
    monkeypatch.setattr(options, "elm", device)
    device.init_can()
    device.set_can_addr("7A", ECU)
    return device


def test_start_of_the_box(box, device):
    assert device.connectionStat()
    assert box.memory[0] == b"\x01\x02" + bytes(510) and box.memory[0x200] == bytes(256) + b"\x03\x04"
    # Started after the loading
    assert list(box.memory)[0] == 0xE600 and box.memory[0xE600] == b"\x00"
    assert (box.registers[0x00], box.registers[0x3F], box.registers[0x4F]) == (b"\x0A", b"\x40", b"\x1C")
    assert box.registers[0xF0] == b"\x55\x55" + bytes(13)


def test_short_requests(box, device):
    assert device.start_session_can("10C0")
    assert device.send_can("21FE").startswith("NR:12")
    # Identifiers as the registers of the controller hold them
    assert box.sent[0] == (b"\xFC\x00\x00\x00", 0x88) and box.listening == b"\xFD\x00\x00\x00\x00"


def test_29_bit_addresses(box, device):
    device.set_can_addr("51", ECU_29BIT)
    assert device.send_can("10C0") == "50 C0"
    assert box.sent[-1] == ((0x18DA51F1 << 3).to_bytes(4, "big"), 0x8C)
    assert box.listening == (0x18DAF151 << 3).to_bytes(4, "big") + b"\x04"


def test_long_answer(device):
    assert device.send_can("21A0") == " ".join("%02X" % b for b in b"\x61\xA0" + LONG)


@pytest.mark.parametrize("block_size, separation, waits", [(0, 0, 0), (0, 10, 0), (8, 0, 2), (1, 5, 0), (40, 2, 0)])
@pytest.mark.parametrize("length", [6, 11, 12, 13, 100, 600])
def test_long_request(box, device, block_size, separation, waits, length):
    box.block_size, box.separation, box.waits = block_size, separation, waits
    request = b"\x3B\xA0" + LONG[:length]
    assert device.send_can(request.hex()) == "7B A0"
    assert box.last_request == request
    assert set(box.delays) == ({separation} if separation else set())


def test_late_frame_is_forgotten(box, device):
    box.frames.append(b"\x02\x50\x99")
    assert device.send_can("10C0") == "50 C0"


def test_speed_without_acknowledgement(box, device):
    device.set_can_addr("7A", ECU, canline=2)
    assert box.registers[0x3F] + box.registers[0x4F] == b"\x41\x2B"
    assert device.send_can("10C0") == "WRONG RESPONSE"
    assert device.connectionStat()


def test_unplugged_then_connected_again(box, device):
    box.plugged = False
    assert device.send_can("10C0") == "WRONG RESPONSE"
    assert not device.connectionStat() and not box.opened
    box.plugged = True
    assert elm_mod.reconnect_elm() is True
    assert isinstance(options.elm, usbdiag.UsbDiag3Device) and options.elm.adapter_type == "DERLEK"


def test_kline_is_refused(device, capsys):
    assert device.set_iso_addr("7A", ECU) is False
    assert "USB-DIAG3" in capsys.readouterr().out


def test_monitoring_needs_one_address(box, device):
    device.init_can_sniffer("", 500000)
    assert "one CAN address" in options.last_error
    device.init_can_sniffer("7E8", 500000)
    box.frames.append(b"\x01\x02\x03")
    received = []

    def callback(data):
        received.append(data)
        device.monitorstop = True

    device.monitorstop = False
    device.monitor_can_bus(callback)
    assert received == ["010203"]
    assert device.send_can("10C0") == "50 C0"


@pytest.mark.parametrize("content, message", [
    (None, "needs the file DevDiagFirmware.xml"), ("<devices/>", "No valid firmware"), ("<dev", "No valid firmware"),
    (FIRMWARE.replace("03 04", "03 0"), "No valid firmware"), (FIRMWARE.replace("0300", "3FFF"), "No valid firmware")])
def test_firmware_problems_are_reported(box, folder, content, message):
    file = folder / "DevDiagFirmware.xml"
    file.unlink()
    if content is not None:
        file.write_text(content)
    device = usbdiag.UsbDiag3Device(usbdiag.PORT, 38400)
    assert options.elm_failed and message in options.last_error
    assert not device.connectionStat() and not box.opened and not box.memory


def test_box_is_listed_as_a_port(monkeypatch):
    monkeypatch.setattr(options, "configuration", {"doip_scan": False})
    monkeypatch.setattr(elm_mod, "_usb_port_cache", None)
    monkeypatch.setattr(elm_mod.list_ports, "comports", lambda: [])
    for plugged in (True, False):
        monkeypatch.setattr(usbdiag, "is_plugged", lambda: plugged)
        monkeypatch.setattr(elm_mod, "_usb_diag3_cache", plugged)
        assert [port[0] for port in elm_mod.get_available_ports()] == (["USB-DIAG3"] if plugged else [])


def test_missing_box(monkeypatch):
    monkeypatch.setattr(usbdiag, "_", lambda text: text)
    monkeypatch.setattr(usbdiag, "_windows_instances", lambda: [])
    monkeypatch.setattr(usbdiag, "_find_libusb", lambda: None)
    assert usbdiag.is_plugged() is False
    for pipes in (usbdiag.WinUsbPipes(), usbdiag.LibUsbPipes()):
        with pytest.raises(J2534Error, match="plugged in"):
            usbdiag.UsbDiag3Lib(pipes).open()
