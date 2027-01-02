"""Unit tests for the J2534 PassThru backend.

The vendor DLL, the Windows registry and the clock are replaced by fakes, so the tests
need no hardware or driver and run the same way on Windows, Linux and macOS.
"""

import sys
from types import SimpleNamespace

import pytest

from ddt4all.core.elm import elm as elm_mod
from ddt4all.core.j2534 import j2534_device as j2534
import ddt4all.options as options

ECU = {'idTx': '743', 'idRx': '763', 'ecuname': 'TdB', 'brp': '0'}
ECU_29BIT = {'idTx': '18DA51F1', 'idRx': '18DAF151', 'ecuname': 'TdB29', 'brp': '0'}
REAL_PLATFORM = sys.platform


class Clock:
    """Simulated time: only advances while the fake DLL waits for a message."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeDll:
    """Minimal PassThru DLL recording what the backend asks for."""

    def __init__(self, clock):
        self.clock = clock
        self.open_result = 0
        self.connect_result = 0
        self.write_result = 0
        self.refused_params = set()
        self.vbatt_mv = 12400
        self.opened = 0
        self.closed = 0
        self.connections = []   # (protocol, flags, baud)
        self.disconnected = []
        self.filters = []       # (type, mask, pattern, flow control, flags)
        self.stopped_filters = []
        self.config = {}
        self.sent = []          # (CAN id, payload, flags)
        self.replies = {}       # request payload -> [(RxStatus, data) or delay in seconds]
        self.queue = []
        self.kline_sent = []    # messages on the K-line, without checksum
        self.kline_replies = {}
        self.inits = []         # initialisations asked for
        self.init_results = {}  # kind -> code

    @staticmethod
    def _split(ref):
        msg = ref._obj
        raw = bytes(msg.Data[:msg.DataSize])
        return int.from_bytes(raw[:4], "big"), raw[4:]

    def PassThruOpen(self, name, device_id):
        if self.open_result == 0:
            self.opened += 1
            device_id._obj.value = 1
        return self.open_result

    def PassThruClose(self, device_id):
        self.closed += 1
        return 0

    def PassThruConnect(self, device_id, protocol, flags, baud, channel):
        if self.connect_result == 0:
            self.connections.append((protocol, flags, baud))
            channel._obj.value = len(self.connections)
        return self.connect_result

    def PassThruDisconnect(self, channel):
        self.disconnected.append(channel)
        return 0

    def PassThruIoctl(self, handle, ioctl, data_in, data_out):
        if ioctl == j2534.SET_CONFIG:
            cfg = data_in._obj
            params = {cfg.ConfigPtr[i].Parameter: cfg.ConfigPtr[i].Value for i in range(cfg.NumOfParams)}
            if self.refused_params & set(params):
                return 0x05
            self.config.update(params)
        elif ioctl == j2534.READ_VBATT:
            data_out._obj.value = self.vbatt_mv
        elif ioctl == j2534.CLEAR_RX_BUFFER:
            self.queue = []
        elif ioctl == j2534.FAST_INIT:
            self.inits.append(("fast", bytes(data_in._obj.Data[:data_in._obj.DataSize]).hex()))
            return self.init_results.get("fast", 0)
        elif ioctl == j2534.FIVE_BAUD_INIT:
            assert (data_in._obj.NumOfBytes, data_out._obj.NumOfBytes) == (1, 2)
            self.inits.append(("slow", "%02x" % data_in._obj.BytePtr[0]))
            return self.init_results.get("slow", 0)
        return 0

    def PassThruStartMsgFilter(self, channel, kind, mask, pattern, flow, filter_id):
        self.filters.append((kind, self._split(mask)[0], self._split(pattern)[0],
                             self._split(flow)[0] if flow is not None else None, pattern._obj.TxFlags))
        filter_id._obj.value = len(self.filters)
        return 0

    def PassThruStopMsgFilter(self, channel, filter_id):
        self.stopped_filters.append(filter_id)
        return 0

    def PassThruWriteMsgs(self, channel, msg, count, timeout):
        if self.write_result == 0 and msg._obj.ProtocolID == j2534.ISO14230:
            data = bytes(msg._obj.Data[:msg._obj.DataSize])
            self.kline_sent.append(data.hex())
            self.queue.extend(self.kline_replies.get(data.hex(), []))
        elif self.write_result == 0:
            can_id, payload = self._split(msg)
            self.sent.append((can_id, payload, msg._obj.TxFlags))
            self.queue.extend(self.replies.get(payload, []))
        return self.write_result

    def PassThruReadMsgs(self, channel, msg, count, timeout):
        if not self.queue:
            self.clock.now += timeout / 1000.0
            count._obj.value = 0
            return j2534.ERR_BUFFER_EMPTY
        item = self.queue.pop(0)
        if not isinstance(item, tuple):  # silence on the bus for that many seconds
            self.clock.now += item
            count._obj.value = 0
            return j2534.ERR_BUFFER_EMPTY
        status, data = item
        raw = data if self.connections[-1][0] == j2534.ISO14230 else (0x763).to_bytes(4, "big") + data
        msg._obj.RxStatus = status
        msg._obj.DataSize = len(raw)
        msg._obj.Data[:len(raw)] = raw
        count._obj.value = 1
        return 0

    def PassThruGetLastError(self, buf):
        buf.value = b"driver says no"
        return 0

    def reply(self, request, *messages):
        self.replies[bytes.fromhex(request)] = [
            (0, bytes.fromhex(m)) if isinstance(m, str) else m for m in messages]


@pytest.fixture
def set_platform(monkeypatch):
    """Change sys.platform for the J2534 module only."""
    def _set(platform):
        monkeypatch.setattr(j2534, "sys", SimpleNamespace(platform=platform))
    return _set


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    for name, value in (("simulation_mode", False), ("cantimeout", 0), ("log", ""), ("last_error", ""),
                        ("elm_failed", False), ("port_speed", 38400), ("elm", None), ("port", "fake.dll")):
        monkeypatch.setattr(options, name, value)
    monkeypatch.setattr(j2534, "_", lambda text: text)
    monkeypatch.setattr(j2534, "USE_PADDING", True)
    for name in ("SAMPLE_POINT", "SJW"):
        monkeypatch.delenv("DDT4ALL_J2534_" + name, raising=False)


@pytest.fixture
def dll(monkeypatch, set_platform, tmp_path):
    clock = Clock()
    fake = FakeDll(clock)
    set_platform("win32")
    monkeypatch.setattr(options, "dtt4all_time", clock)
    monkeypatch.setattr(j2534, "get_logs_dir", lambda: tmp_path)
    # ctypes.WinDLL does not exist on Linux / macOS
    monkeypatch.setattr(j2534.ctypes, "WinDLL", lambda path: fake, raising=False)
    return fake


@pytest.fixture
def device(dll):
    dev = j2534.J2534Device("fake.dll", 38400)
    dev.init_can()
    return dev


@pytest.fixture
def connected(device):
    device.set_can_addr("51", ECU)
    return device


# ---- platform safety ------------------------------------------------------------

@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_other_platforms_never_touch_windows_apis(monkeypatch, set_platform, platform):
    monkeypatch.setitem(sys.modules, "winreg", None)  # importing winreg now fails
    monkeypatch.delattr(j2534.ctypes, "WinDLL", raising=False)
    set_platform(platform)

    assert j2534.list_j2534_devices() == []
    assert j2534.scan_j2534_devices() == []
    with pytest.raises(j2534.J2534Error, match="only available on Windows"):
        j2534.J2534Lib("fake.dll")


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_opening_a_device_on_other_platforms_fails_cleanly(set_platform, platform):
    set_platform(platform)
    device = j2534.J2534Device("fake.dll", 38400)
    assert options.elm_failed is True
    assert "only available on Windows" in options.last_error
    assert device.connectionStat() is False


@pytest.mark.skipif(REAL_PLATFORM == "win32", reason="checks a real Linux / macOS system")
def test_no_devices_on_a_real_non_windows_system():
    assert j2534.scan_j2534_devices() == []


# ---- driver discovery -----------------------------------------------------------

class FakeWinreg:
    HKEY_LOCAL_MACHINE = "HKLM"
    KEY_READ = 1
    KEY_WOW64_32KEY = 0x200

    class Key:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def __init__(self, native, view32=None):
        self.native = native
        self.view32 = view32

    def OpenKey(self, root, name, reserved=0, access=0):
        if isinstance(root, self.Key):
            return self.Key(root.data[name])
        drivers = self.view32 if access & self.KEY_WOW64_32KEY else self.native
        if drivers is None:
            raise OSError("key not found")
        return self.Key(drivers)

    def EnumKey(self, key, index):
        try:
            return list(key.data)[index]
        except IndexError:
            raise OSError("no more keys")

    def QueryValueEx(self, key, name):
        if name not in key.data:
            raise OSError("value not found")
        return key.data[name], 1


OPENPORT = {"Name": "OpenPort 2.0", "Vendor": "Tactrix", "FunctionLibrary": r"C:\op20pt32.dll", "ISO15765": 1}


@pytest.fixture
def registry(monkeypatch, set_platform):
    def _install(native, view32=None, pointer_size=8):
        import struct
        set_platform("win32")
        monkeypatch.setitem(sys.modules, "winreg", FakeWinreg(native, view32))
        monkeypatch.setattr(struct, "calcsize", lambda fmt: pointer_size)
    return _install


def test_no_driver_installed(registry):
    registry(None)
    assert j2534.list_j2534_devices() == []


def test_driver_details_are_read_from_the_registry(registry):
    registry({"Tactrix": OPENPORT}, pointer_size=4)
    assert j2534.list_j2534_devices() == [
        {"key": "Tactrix", "name": "OpenPort 2.0", "vendor": "Tactrix", "iso15765": True,
         "dll": r"C:\op20pt32.dll"}]


def test_incomplete_registry_entries(registry):
    registry({"NoDll": {"Name": "broken"},
              "Minimal": {"FunctionLibrary": "min.dll"},
              "NoCan": {"FunctionLibrary": "nocan.dll", "ISO15765": 0}}, pointer_size=4)
    devices = {d["key"]: d for d in j2534.list_j2534_devices()}
    assert set(devices) == {"Minimal", "NoCan"}
    assert devices["Minimal"]["name"] == "Minimal"
    assert devices["Minimal"]["iso15765"] is True
    assert devices["NoCan"]["iso15765"] is False


def test_64bit_python_flags_32bit_drivers(registry):
    registry(None, {"Tactrix": OPENPORT})
    device, = j2534.scan_j2534_devices()
    assert device["needs_32bit_python"] is True
    assert device["status"] == "error"
    assert "32-bit Python" in device["message"]


def test_driver_present_in_both_registry_views_is_listed_once(registry):
    registry({"Tactrix": OPENPORT}, {"Tactrix": OPENPORT})
    device, = j2534.list_j2534_devices()
    assert "needs_32bit_python" not in device


def test_scan_reports_a_missing_dll(registry):
    registry({"Gone": {"FunctionLibrary": "/does/not/exist.dll"}})
    device, = j2534.scan_j2534_devices()
    assert device["status"] == "error"
    assert "DLL not found" in device["message"]


@pytest.mark.parametrize("code, status", [
    (0, "online"),
    (j2534.ERR_DEVICE_NOT_CONNECTED, "offline"),
    (j2534.ERR_DEVICE_IN_USE, "busy"),
    (0x07, "error"),
])
def test_probe_status(dll, code, status):
    dll.open_result = code
    assert j2534.probe_device("fake.dll")[0] == status
    assert dll.closed == dll.opened  # the device is always released


def test_probe_reports_a_dll_that_cannot_be_loaded(monkeypatch, dll):
    def fail(path):
        raise OSError("not a valid Win32 application")
    monkeypatch.setattr(j2534.ctypes, "WinDLL", fail, raising=False)
    status, message = j2534.probe_device("fake.dll")
    assert status == "error"
    assert "Cannot load fake.dll" in message


# ---- opening / closing ----------------------------------------------------------

def test_open_device(device):
    assert options.elm_failed is False
    assert device.connectionStat() is True
    assert device.get_voltage() == pytest.approx(12.4)


def test_open_failure_is_reported(dll):
    dll.open_result = j2534.ERR_DEVICE_NOT_CONNECTED
    device = j2534.J2534Device("fake.dll", 38400)
    assert options.elm_failed is True
    assert "PassThruOpen failed (0x08) driver says no" in options.last_error
    assert device.connectionStat() is False


def test_release_closes_channel_and_device(dll, connected):
    connected.__del__()
    assert dll.stopped_filters == [1]
    assert dll.disconnected == [1]
    assert dll.closed == 1
    assert connected.connectionStat() is False


# ---- channel setup --------------------------------------------------------------

def test_11bit_channel_and_flow_control_filter(dll, device):
    assert device.set_can_addr("51", ECU) == ('743', '763')
    assert dll.connections == [(j2534.ISO15765, 0, 500000)]
    assert dll.config == {j2534.ISO15765_BS: 0, j2534.ISO15765_STMIN: 0}
    assert dll.filters == [(j2534.FLOW_CONTROL_FILTER, 0xFFFFFFFF, 0x763, 0x743, j2534.ISO15765_FRAME_PAD)]


def test_29bit_channel(dll, device):
    device.set_can_addr("51", ECU_29BIT)
    assert dll.connections == [(j2534.ISO15765, j2534.CAN_29BIT_ID, 500000)]
    assert dll.filters == [(j2534.FLOW_CONTROL_FILTER, 0xFFFFFFFF, 0x18DAF151, 0x18DA51F1,
                            j2534.ISO15765_FRAME_PAD | j2534.CAN_29BIT_ID)]


@pytest.mark.parametrize("canline, brp, baud", [
    (0, '0', 500000),
    (0, '1', 250000),
    (0, '01', 500000),  # double BRP: no detection, 500 kbps is assumed
    (-1, '1', 250000),
    (1, '1', 500000),   # the selector wins over the ECU file
    (2, '0', 250000),
])
def test_bus_speed(dll, device, canline, brp, baud):
    device.set_can_addr("51", dict(ECU, brp=brp), canline)
    assert dll.connections[-1][2] == baud


def test_ids_come_from_the_addressing_tables_when_the_ecu_has_none(monkeypatch, device):
    monkeypatch.setattr(elm_mod, "dnat", {"26": "745"})
    monkeypatch.setattr(elm_mod, "snat", {"26": "765"})
    assert device.set_can_addr("26", {'ecuname': 'UCH'}) == ("745", "765")


def test_unknown_address_is_an_error_not_a_crash(dll, device):
    device.set_can_addr("ZZ", {'ecuname': 'unknown'})
    assert options.last_error
    assert device.send_can("10C0") == ""
    assert dll.sent == []


def test_channel_is_reused_for_another_ecu_at_the_same_speed(dll, connected):
    connected.set_can_addr("26", dict(ECU, idTx='745', idRx='765'))
    assert len(dll.connections) == 1
    assert dll.stopped_filters == [1]
    assert dll.filters[-1][2:4] == (0x765, 0x745)


def test_channel_is_reopened_when_the_speed_changes(dll, connected):
    connected.set_can_addr("26", ECU, 2)
    assert [c[2] for c in dll.connections] == [500000, 250000]
    assert dll.disconnected == [1]


def test_channel_failure_is_reported(dll, device):
    dll.connect_result = 0x07
    device.set_can_addr("51", ECU)
    assert "PassThruConnect failed" in options.last_error
    assert device.send_can("10C0") == ""


def test_padding_can_be_disabled(monkeypatch, dll, device):
    monkeypatch.setattr(j2534, "USE_PADDING", False)
    device.set_can_addr("51", ECU)
    device.send_can("10C0")
    assert dll.sent[0][2] == 0


def test_refused_bit_timing_does_not_prevent_the_connection(monkeypatch, dll, device):
    monkeypatch.setenv("DDT4ALL_J2534_SAMPLE_POINT", "86")
    monkeypatch.setenv("DDT4ALL_J2534_SJW", "7")
    dll.refused_params = {j2534.BIT_SAMPLE_POINT}
    device.set_can_addr("51", ECU)
    assert dll.config[j2534.SYNC_JUMP_WIDTH] == 7
    assert j2534.BIT_SAMPLE_POINT not in dll.config
    assert len(dll.filters) == 1


# ---- requests -------------------------------------------------------------------

def test_positive_response(dll, connected):
    dll.reply("22F190", "62F1905646")
    assert connected.send_can("22 F1 90") == "62 F1 90 56 46"
    assert dll.sent == [(0x743, bytes.fromhex("22F190"), j2534.ISO15765_FRAME_PAD)]


def test_request_goes_through_the_common_elm_interface(dll, connected):
    dll.reply("2180", "6180AABB")
    assert connected.request("2180", positive="61").strip() == "61 80 AA BB"


def test_start_session_sends_the_request_once(dll, connected):
    dll.reply("10C0", "50C0")
    assert connected.start_session_can("10C0") is True
    assert len(dll.sent) == 1


def test_start_session_without_answer(connected):
    assert connected.start_session_can("10C0") is False


def test_negative_response(dll, connected):
    dll.reply("2181", "7F2112")
    assert connected.send_can("2181") == "NR:12:" + j2534.negrsp["12"]


def test_unknown_negative_response_code(dll, connected):
    assert "FE" not in j2534.negrsp
    dll.reply("2181", "7F21FE")
    assert connected.send_can("2181") == "WRONG RESPONSE"


def test_response_pending_extends_the_timeout(dll, connected):
    # the final answer comes 3 s later, well after the normal 1 s timeout
    dll.reply("3101", "7F3178", 3.0, "7101")
    assert connected.send_can("3101") == "71 01"


def test_start_of_multiframe_response_extends_the_timeout(dll, connected):
    dll.reply("2180", 0.9, (j2534.START_OF_MESSAGE, b""), 0.5, "6180AABB")
    assert connected.send_can("2180") == "61 80 AA BB"


def test_echo_and_unrelated_messages_are_ignored(dll, connected):
    dll.reply("2180",
              (j2534.TX_MSG_TYPE, bytes.fromhex("6180FF")),    # our own frame
              (j2534.TX_INDICATION, b""),
              "7F2212",                                        # negative answer to another service
              "0102",                                          # periodic broadcast
              "6180AA")
    assert connected.send_can("2180") == "61 80 AA"


def test_timeout_returns_no_data(dll, connected):
    start = dll.clock.now
    assert connected.send_can("2180") == ""
    assert dll.clock.now - start == pytest.approx(1.0, abs=0.11)
    assert connected.error_timeout == 1


def test_configured_can_timeout_is_used(monkeypatch, dll, device):
    monkeypatch.setattr(options, "cantimeout", 300)
    device.set_can_addr("51", ECU)
    start = dll.clock.now
    device.send_can("2180")
    assert dll.clock.now - start == pytest.approx(0.3, abs=0.11)
    device.set_can_timeout(0)
    assert device.response_timeout == j2534.DEFAULT_RESPONSE_TIMEOUT


@pytest.mark.parametrize("command, result", [("123", "ODD ERROR"), ("ZZ", "HEX ERROR")])
def test_invalid_commands_are_not_sent(dll, connected, command, result):
    assert connected.send_can(command) == result
    assert dll.sent == []


def test_simulation_mode_sends_nothing(monkeypatch, dll, connected):
    monkeypatch.setattr(options, "simulation_mode", True)
    assert connected.send_can("2180") == ""
    assert dll.sent == []


@pytest.mark.parametrize("command", ["AT SP 6", "STPX", "at z"])
def test_elm_commands_are_ignored(dll, connected, command):
    assert connected.send_cmd(command) == "OK"
    assert "OK" in connected.send_raw(command)
    assert dll.sent == []


def test_iso8_is_refused(dll, device):
    device.init_iso()
    assert device.set_iso8_addr("26", ECU) is False
    assert "ISO8" in device.kline_error
    assert device.send_cmd("2180") == "WRONG RESPONSE"
    assert dll.sent == [] and dll.kline_sent == []


# ---- K-line (KWP2000) ------------------------------------------------------------

def frames(*messages):
    return [(0, bytes.fromhex(m)) if isinstance(m, str) else m for m in messages]


@pytest.fixture
def kline(dll, device, monkeypatch):
    monkeypatch.setattr(options, "opt_si", False)
    device.init_iso()
    assert device.set_iso_addr("7A", {"ecuname": "S2000", "protocol": "KWP2000"}) is True
    return device


def test_kline_fast_init(dll, kline):
    assert dll.connections == [(j2534.ISO14230, 0, 10400)]
    assert dll.filters == [(j2534.PASS_FILTER, 0, 0, None, 0)]
    assert dll.inits == [("fast", "817af181")]


@pytest.mark.parametrize("slow, results, inits, success", [
    (True, {}, ["slow"], True),
    (True, {"slow": j2534.ERR_FAILED}, ["slow", "fast"], True),
    (False, {"fast": j2534.ERR_TIMEOUT}, ["fast", "slow"], True),
    (False, {"fast": j2534.ERR_FAILED, "slow": j2534.ERR_FAILED}, ["fast", "slow"], False),
    (False, {"fast": 0x01}, ["fast"], False),  # not supported by this driver
])
def test_kline_init_of_the_file_then_the_other_one(dll, device, monkeypatch, slow, results, inits, success):
    monkeypatch.setattr(options, "opt_si", slow)
    dll.init_results = results
    device.init_iso()
    assert device.set_iso_addr("7A", ECU) is success
    assert [kind for kind, _data in dll.inits] == inits
    assert all(data == "7a" for kind, data in dll.inits if kind == "slow")
    assert bool(device.kline_error) is not success
    assert (dll.disconnected == []) is success
    assert device.connectionStat()


def test_kline_responses(dll, kline):
    dll.kline_replies = {
        "827af12180": frames("827af12180",          # echo of the adapter
                             "83f10d61800c",        # another ECU
                             (j2534.START_OF_MESSAGE, b""),
                             "83f17a7f2178", "83f17a61800155"),  # the last byte is the checksum
        "827af12181": frames("80f17a0361810266"),   # length in its own byte
        "827af12182": frames("0361820377"),         # without addresses
        "827af12183": frames("83f17a7f2112"),
        "827af12184": frames("8af17a6184"),         # incomplete
    }
    assert kline.request("2180", cache=False).strip() == "61 80 01"
    assert kline.request("21 81", cache=False).strip() == "61 81 02"
    assert kline.request("2182", cache=False).strip() == "61 82 03"
    assert kline.request("2183", cache=False).strip() == "7F 21 12"
    assert kline.request("2184", cache=False).strip() == "NO DATA"


def test_kline_long_request(dll, kline):
    kline.send_cmd("3B80" + "00" * 61)
    kline.send_cmd("3B80" + "00" * 62)
    assert dll.kline_sent[0].startswith("bf7af13b80")
    assert dll.kline_sent[1].startswith("807af1403b80")
    assert kline.send_cmd("3B80" + "00" * 254) == "WRONG RESPONSE"


def test_kline_times_of_the_ecu_file(dll, device):
    device.init_iso()
    assert device.set_iso_addr("7A", dict(ECU, byteDelay=10, requestDelay=300, replyTimeout=1500))
    assert dll.config == {j2534.P4_MIN: 20}
    assert device.busLoad == 0.3
    dll.kline_replies["827af12180"] = [1.4] + frames("82f17a6180")
    assert device.request("2180", cache=False).strip() == "61 80"
    device.init_can()
    assert device.busLoad == 0


def test_kline_is_released(dll, kline):
    kline.init_can()
    assert dll.kline_sent == ["817af182"]
    assert dll.disconnected == [1]
    kline.set_can_addr("51", ECU)
    assert dll.connections[-1][0] == j2534.ISO15765
    dll.reply("2180", "6180")
    assert kline.send_can("2180") == "61 80"


def test_unplugged_device_on_the_kline(dll, kline):
    dll.write_result = j2534.ERR_DEVICE_NOT_CONNECTED
    assert kline.send_cmd("2180") == "WRONG RESPONSE"
    assert not kline.connectionStat()


def test_write_error_keeps_the_connection(dll, connected):
    dll.write_result = 0x07
    assert connected.send_can("2180") == "WRONG RESPONSE"
    assert connected.error_can == 1
    assert connected.connectionStat() is True


def test_unplugged_device_is_detected(dll, connected):
    dll.write_result = j2534.ERR_DEVICE_NOT_CONNECTED
    assert connected.send_can("2180") == "WRONG RESPONSE"
    assert connected.connectionStat() is False


# ---- reconnection ---------------------------------------------------------------

def test_reconnect_releases_then_reopens_the_device(monkeypatch, dll, connected):
    monkeypatch.setattr(options, "elm", connected)
    assert elm_mod.reconnect_elm() is True
    assert options.elm is not connected
    assert isinstance(options.elm, j2534.J2534Device)
    assert (dll.opened, dll.closed) == (2, 1)


def test_reconnect_fails_while_the_device_is_unplugged(monkeypatch, dll, connected):
    monkeypatch.setattr(options, "elm", connected)
    dll.open_result = j2534.ERR_DEVICE_NOT_CONNECTED
    assert elm_mod.reconnect_elm() is False
    assert options.elm is connected


# ---- logs -----------------------------------------------------------------------

def test_exchanges_are_logged(monkeypatch, dll, tmp_path):
    monkeypatch.setattr(options, "log", "test")
    device = j2534.J2534Device("fake.dll", 38400)
    try:
        device.init_can()
        device.set_can_addr("51", ECU)
        dll.reply("2180", "6180")
        device.send_can("2180")
        text = (tmp_path / "elm_test.txt").read_text(encoding="utf-8")
        assert "Request: 2180" in text
        assert "Response: 61 80" in text
    finally:
        device.lf.close()
        device.vf.close()
    # the macro plugin may close the files while the device is still in use
    assert device.send_can("2180") == "61 80"


# ---- CAN sniffer ----------------------------------------------------------------

@pytest.mark.parametrize("address, bus_speed, baud, mask, pattern", [
    ("", 500000, 500000, 0, 0),
    ("7E8", 250000, 250000, 0x7FF, 0x7E8),
])
def test_sniffer_uses_a_raw_can_channel(dll, connected, address, bus_speed, baud, mask, pattern):
    connected.init_can_sniffer(address, bus_speed)
    assert dll.disconnected == [1]  # the ISO15765 channel is released first
    assert dll.connections[-1] == (j2534.CAN, 0, baud)
    assert dll.filters[-1] == (j2534.PASS_FILTER, mask, pattern, None, 0)


def test_sniffer_reports_frames_then_diagnostics_resume(dll, connected):
    connected.init_can_sniffer("", 500000)
    dll.queue = [(0, bytes.fromhex("0102")), (j2534.TX_MSG_TYPE, bytes.fromhex("FF")), (0, bytes.fromhex("0A0B"))]
    frames = []

    def on_frame(frame):
        frames.append(frame)
        connected.monitorstop = len(frames) == 2

    connected.monitor_can_bus(on_frame)
    assert frames == ["0102", "0A0B"]
    assert dll.disconnected == [1, 2]

    dll.reply("2180", "6180")
    assert connected.send_can("2180") == "61 80"
    assert dll.connections[-1] == (j2534.ISO15765, 0, 500000)
