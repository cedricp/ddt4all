"""J2534 (PassThru) backend for DDT4All -- CAN / ISO15765 and KWP2000 on the K-line.

Status: device detection, CAN ECU scan and connecting to ECUs tested on real hardware
with Tactrix OpenPort 2.0 and GODIAG GD101. Writing to ECUs, the CAN sniffer and
automatic reconnection are NOT tested on hardware yet, nor is the K-line.
Constants follow SAE J2534-1 v04.04.
Windows only. A 32-bit driver (OpenPort 2.0) needs 32-bit Python; 64-bit drivers need 64-bit Python.

Generic by design: nothing here is OpenPort-specific. Any driver registered under
HKLM\\SOFTWARE\\PassThruSupport.04.04 (Tactrix OpenPort 2.0, GODIAG GD101, ...) is listed by
list_j2534_devices(), and scan_j2534_devices() tells which of them has a device plugged in
right now -- that is what the "J2534 PassThru" tile / dialog should show.

Design: J2534Device subclasses ELM and keeps its public interface, so the rest of
DDT4All (ecu.py, UI) can keep calling options.elm.request() / set_can_addr() /
start_session_can() unchanged. ISO-TP framing and flow control are done by the
device, so none of the ELM send_can* framing code is used here.

elm.py must NOT import this module at top level (circular import) -- import it
lazily inside get_available_ports() / reconnect_elm().
"""

import ctypes
import os
import string
import sys
import threading
import time
from ctypes import byref
from datetime import datetime
from pathlib import Path

import ddt4all.options as options
from ddt4all.core.elm import elm as elm_mod
from ddt4all.core.elm.constants import negrsp
from ddt4all.file_manager import get_logs_dir

_ = options.translator('ddt4all')

# ---- J2534-1 v04.04 constants -----------------------------------------------
ISO14230 = 4
CAN = 5
ISO15765 = 6
PASS_FILTER = 1
CAN_29BIT_ID = 0x100
ISO15765_FRAME_PAD = 0x40
FLOW_CONTROL_FILTER = 3

# PassThruIoctl IDs
SET_CONFIG = 0x02
READ_VBATT = 0x03
FIVE_BAUD_INIT = 0x04
FAST_INIT = 0x05
CLEAR_RX_BUFFER = 0x08

# SET_CONFIG parameters
P4_MIN = 0x0C             # K-line: time between the bytes of the tester, in half milliseconds
ISO15765_BS = 0x1E
ISO15765_STMIN = 0x1F
BIT_SAMPLE_POINT = 0x17   # optional: percent of the bit time (driver dependent)
SYNC_JUMP_WIDTH = 0x18    # optional: percent of the bit time (driver dependent)

# RxStatus bits
TX_MSG_TYPE = 0x01
START_OF_MESSAGE = 0x02
TX_INDICATION = 0x08

# return codes
STATUS_NOERROR = 0x00
ERR_FAILED = 0x07
ERR_DEVICE_NOT_CONNECTED = 0x08
ERR_TIMEOUT = 0x09
ERR_BUFFER_EMPTY = 0x10
ERR_DEVICE_IN_USE = 0x14

DEFAULT_RESPONSE_TIMEOUT = 1.0  # seconds to wait for the first response frame (ELM: AT ST FF)

KLINE_BAUD = 10400
KLINE_TESTER = 0xF1
KLINE_BYTE_DELAY = 5  # milliseconds, the one of the adapters
START_COMMUNICATION = b"\x81"
STOP_COMMUNICATION = b"\x82"


def _env_flag(name, default):
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() not in ("0", "false", "no", "off")


def _env_int(name):
    try:
        return int(os.environ.get(name, "").strip())
    except ValueError:
        return None


# Experiment switches (environment variables, read at start-up):
#   DDT4ALL_J2534_PADDING=0       send unpadded ISO-TP frames, like the ELM path does (default: padded)
#   DDT4ALL_J2534_SAMPLE_POINT=86 best-effort BIT_SAMPLE_POINT in percent (ignored if the driver refuses it)
#   DDT4ALL_J2534_SJW=7           best-effort SYNC_JUMP_WIDTH in percent (ignored if the driver refuses it)
USE_PADDING = _env_flag("DDT4ALL_J2534_PADDING", True)

ULONG = ctypes.c_uint32


class PASSTHRU_MSG(ctypes.Structure):
    _fields_ = [("ProtocolID", ULONG),
                ("RxStatus", ULONG),
                ("TxFlags", ULONG),
                ("Timestamp", ULONG),
                ("DataSize", ULONG),
                ("ExtraDataIndex", ULONG),
                ("Data", ctypes.c_ubyte * 4128)]


class SCONFIG(ctypes.Structure):
    _fields_ = [("Parameter", ULONG), ("Value", ULONG)]


class SCONFIG_LIST(ctypes.Structure):
    _fields_ = [("NumOfParams", ULONG), ("ConfigPtr", ctypes.POINTER(SCONFIG))]


class SBYTE_ARRAY(ctypes.Structure):
    _fields_ = [("NumOfBytes", ULONG), ("BytePtr", ctypes.POINTER(ctypes.c_ubyte))]


def kline_message_bytes(ecu, payload):
    """KWP2000 message (ISO 14230-2) without its checksum, which the adapter adds."""
    if len(payload) > 0x3F:
        return bytes((0x80, ecu, KLINE_TESTER, len(payload))) + bytes(payload)
    return bytes((0x80 | len(payload), ecu, KLINE_TESTER)) + bytes(payload)


def kline_payload(message, ecu):
    """Data of a KWP2000 message, empty when it does not come from this ECU or is incomplete."""
    if not message:
        return b""
    start = 1
    if message[0] & 0xC0:  # the addresses follow
        if len(message) < 3 or message[2] != ecu:
            return b""
        start = 3
    length = message[0] & 0x3F
    if length == 0 and len(message) > start:
        length = message[start]
        start += 1
    data = message[start:start + length]
    return data if len(data) == length else b""


class J2534Error(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _enum_registry(view_flag):
    """Read the J2534 04.04 driver list from one registry view."""
    import winreg
    devices = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\PassThruSupport.04.04", 0,
                              winreg.KEY_READ | view_flag)
    except OSError:
        return devices
    index = 0
    while True:
        try:
            key_name = winreg.EnumKey(root, index)
        except OSError:
            break
        index += 1
        try:
            with winreg.OpenKey(root, key_name) as key:
                entry = {"key": key_name, "name": key_name, "vendor": "", "iso15765": True,
                         "dll": str(winreg.QueryValueEx(key, "FunctionLibrary")[0])}
                for value_name, field in (("Name", "name"), ("Vendor", "vendor")):
                    try:
                        entry[field] = str(winreg.QueryValueEx(key, value_name)[0])
                    except OSError:
                        pass
                try:
                    entry["iso15765"] = bool(winreg.QueryValueEx(key, "ISO15765")[0])
                except OSError:
                    pass  # value missing: assume supported
                devices.append(entry)
        except OSError:
            continue
    return devices


def list_j2534_devices():
    """Installed J2534 04.04 drivers (not necessarily plugged in):
    [{'key', 'name', 'vendor', 'dll', 'iso15765', ['needs_32bit_python']}]

    The registry view that is native to the running Python holds the drivers it can load.
    With 64-bit Python the 32-bit view is listed too, flagged 'needs_32bit_python', so the
    user sees *why* e.g. OpenPort 2.0 (32-bit DLL) is unusable instead of it silently missing.
    """
    if sys.platform != "win32":
        return []
    import winreg
    import struct
    devices = _enum_registry(0)
    if struct.calcsize("P") == 8:
        seen = set(d["dll"].lower() for d in devices)
        for entry in _enum_registry(winreg.KEY_WOW64_32KEY):
            if entry["dll"].lower() not in seen:
                entry["needs_32bit_python"] = True
                devices.append(entry)
    return devices


def probe_device(dll_path, timeout=3.0):
    """Briefly PassThruOpen()/PassThruClose() a driver to see whether a device answers.

    Returns (status, message), status being 'online', 'offline' (driver loaded, no device),
    'busy' (another program holds the device) or 'error' (DLL cannot be loaded, driver
    hangs, ...). Driver behaviour varies, so treat 'offline' as "not detected", not proof.
    Runs the driver in a worker thread so a misbehaving DLL cannot freeze the caller.
    """
    result = {"status": "error", "message": "timeout"}

    def worker():
        lib = None
        try:
            lib = J2534Lib(dll_path)
            lib.open()
            result.update(status="online", message="")
        except J2534Error as exc:
            if exc.code == ERR_DEVICE_NOT_CONNECTED:
                status = "offline"
            elif exc.code == ERR_DEVICE_IN_USE:
                status = "busy"
            else:
                status = "error"
            result.update(status=status, message=str(exc))
        except Exception as exc:
            result.update(status="error", message=str(exc))
        finally:
            if lib is not None:
                try:
                    lib.close()
                except Exception:
                    pass

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(timeout)
    return result["status"], result["message"]


def scan_j2534_devices(timeout=3.0):
    """list_j2534_devices() + probe_device() for each driver, one after another.
    Adds 'status' and 'message' to every entry. Blocking -- call from a worker thread."""
    devices = list_j2534_devices()
    for entry in devices:
        if entry.get("needs_32bit_python"):
            entry["status"], entry["message"] = "error", _("32-bit driver: run DDT4All with 32-bit Python")
        elif not os.path.isfile(entry["dll"]):
            entry["status"], entry["message"] = "error", _("DLL not found: ") + entry["dll"]
        else:
            entry["status"], entry["message"] = probe_device(entry["dll"], timeout)
    return devices


class J2534Lib:
    """Thin ctypes wrapper over a J2534 PassThru DLL."""

    def __init__(self, dll_path):
        if sys.platform != "win32":
            raise J2534Error(_("J2534 is only available on Windows"))
        try:
            self.dll = ctypes.WinDLL(dll_path)  # __stdcall
        except OSError as exc:
            raise J2534Error(_("Cannot load %(file)s (32-bit Python required?): %(error)s") % {"file": dll_path, "error": exc})
        self.device_id = ULONG(0)
        self.is_open = False

    def last_error(self):
        buf = ctypes.create_string_buffer(256)
        try:
            self.dll.PassThruGetLastError(buf)
            return buf.value.decode("ascii", "ignore")
        except Exception:
            return ""

    def _chk(self, ret, name):
        if ret != STATUS_NOERROR:
            raise J2534Error("%s failed (0x%02X) %s" % (name, ret, self.last_error()), ret)

    def open(self):
        self._chk(self.dll.PassThruOpen(None, byref(self.device_id)), "PassThruOpen")
        self.is_open = True

    def close(self):
        if self.is_open:
            self.dll.PassThruClose(self.device_id)
            self.is_open = False

    def connect(self, protocol, flags, baud):
        channel = ULONG(0)
        self._chk(self.dll.PassThruConnect(self.device_id, protocol, flags, baud, byref(channel)),
                  "PassThruConnect")
        return channel.value

    def disconnect(self, channel):
        self.dll.PassThruDisconnect(channel)

    def set_config(self, channel, params):
        items = (SCONFIG * len(params))(*[SCONFIG(k, v) for k, v in params.items()])
        cfg = SCONFIG_LIST(len(params), items)
        self._chk(self.dll.PassThruIoctl(channel, SET_CONFIG, byref(cfg), None), "SET_CONFIG")

    def clear_rx(self, channel):
        self.dll.PassThruIoctl(channel, CLEAR_RX_BUFFER, None, None)

    def read_vbatt_mv(self):
        value = ULONG(0)
        # for READ_VBATT the first argument is the DeviceID, not a ChannelID
        self._chk(self.dll.PassThruIoctl(self.device_id, READ_VBATT, None, byref(value)), "READ_VBATT")
        return value.value

    @staticmethod
    def _msg(can_id, payload, flags, protocol=ISO15765):
        msg = PASSTHRU_MSG()
        msg.ProtocolID = protocol
        msg.TxFlags = flags
        data = can_id.to_bytes(4, "big") + bytes(payload)
        msg.DataSize = len(data)
        ctypes.memmove(msg.Data, data, len(data))
        return msg

    def start_flow_filter(self, channel, rx_id, tx_id, flags):
        mask = self._msg(0xFFFFFFFF, b"", flags)
        pattern = self._msg(rx_id, b"", flags)
        flow = self._msg(tx_id, b"", flags)
        filter_id = ULONG(0)
        self._chk(self.dll.PassThruStartMsgFilter(channel, FLOW_CONTROL_FILTER, byref(mask),
                                                  byref(pattern), byref(flow), byref(filter_id)),
                  "PassThruStartMsgFilter")
        return filter_id.value

    def start_pass_filter(self, channel, mask_id, pattern_id, protocol=CAN, flags=0):
        """Raw CAN pass filter (used by the sniffer): mask 0 / pattern 0 passes everything."""
        mask = self._msg(mask_id, b"", flags, protocol)
        pattern = self._msg(pattern_id, b"", flags, protocol)
        filter_id = ULONG(0)
        self._chk(self.dll.PassThruStartMsgFilter(channel, PASS_FILTER, byref(mask), byref(pattern),
                                                  None, byref(filter_id)), "PassThruStartMsgFilter")
        return filter_id.value

    # ---- K-line ----
    @staticmethod
    def _kline_msg(data):
        msg = PASSTHRU_MSG()
        msg.ProtocolID = ISO14230
        msg.DataSize = len(data)
        ctypes.memmove(msg.Data, bytes(data), len(data))
        return msg

    def start_kline_filter(self, channel):
        """Nothing is received without a filter: this one passes everything."""
        mask, pattern = self._kline_msg(b"\0"), self._kline_msg(b"\0")
        filter_id = ULONG(0)
        self._chk(self.dll.PassThruStartMsgFilter(channel, PASS_FILTER, byref(mask), byref(pattern),
                                                  None, byref(filter_id)), "PassThruStartMsgFilter")
        return filter_id.value

    def fast_init(self, channel, data):
        request, answer = self._kline_msg(data), PASSTHRU_MSG()
        self._chk(self.dll.PassThruIoctl(channel, FAST_INIT, byref(request), byref(answer)), "FAST_INIT")

    def five_baud_init(self, channel, address):
        request = (ctypes.c_ubyte * 1)(address)
        key_bytes = (ctypes.c_ubyte * 2)()
        self._chk(self.dll.PassThruIoctl(channel, FIVE_BAUD_INIT, byref(SBYTE_ARRAY(1, request)),
                                         byref(SBYTE_ARRAY(2, key_bytes))), "FIVE_BAUD_INIT")

    def write_kline(self, channel, data, timeout_ms=2000):
        msg = self._kline_msg(data)
        count = ULONG(1)
        self._chk(self.dll.PassThruWriteMsgs(channel, byref(msg), byref(count), timeout_ms),
                  "PassThruWriteMsgs")

    def stop_filter(self, channel, filter_id):
        self.dll.PassThruStopMsgFilter(channel, filter_id)

    def write(self, channel, can_id, payload, flags, timeout_ms=1000, protocol=ISO15765):
        msg = self._msg(can_id, payload, flags, protocol)
        count = ULONG(1)
        self._chk(self.dll.PassThruWriteMsgs(channel, byref(msg), byref(count), timeout_ms),
                  "PassThruWriteMsgs")

    def read(self, channel, timeout_ms):
        """Read one message; None when nothing arrived within timeout_ms."""
        msg = PASSTHRU_MSG()
        count = ULONG(1)
        ret = self.dll.PassThruReadMsgs(channel, byref(msg), byref(count), timeout_ms)
        benign = ret in (STATUS_NOERROR, ERR_TIMEOUT, ERR_BUFFER_EMPTY)
        if benign:
            return msg if count.value > 0 else None
        self._chk(ret, "PassThruReadMsgs")
        return None


class J2534Device(elm_mod.ELM):
    """Drop-in replacement for ELM when talking to a J2534 PassThru device.

    Same constructor signature as ELM: `portName` is the DLL path and `rate`
    is ignored (the CAN bit rate comes from the ECU description).
    """

    is_j2534_device = True
    has_kline = True
    # ISO8 is not KWP2000: its requests, like its key bytes, are the ones of each ECU
    kline_message = options.N_("The J2534 adapters only reach the KWP2000 ECUs of the K-line, not the ISO8 ones")
    kline_error = ""  # why the last connection on the K-line failed
    _kline = None     # (address, fast init, settings of the ECU) of the K-line in use
    open_lib = J2534Lib
    errors = J2534Error  # the ones of _exchange()

    def __init__(self, portName, rate, adapter_type="J2534", maxspeed="No"):
        # Deliberately NOT calling ELM.__init__ (serial port + AT handshake).
        self._lock = threading.RLock()  # one transaction on the channel at a time (like Port._lock)
        self.adapter_type = adapter_type
        self.port = None  # ELM.cmd() touches self.port -- the class default is 0, not None!
        self.stpx_enabled = False
        self.rsp_cache = {}
        self.l1_cache = {}
        self.lib = None
        self.channel = None
        self.filter_id = None
        self._chan_cfg = None
        self._ids = None
        self._tx_id = 0
        self._tx_flags = 0
        self._last_setup = None       # (TXa, RXa, baud, ext29): lets the channel be restored after sniffing
        self._sniff_channel = None
        self._sniff_filter = None
        self._sniffing = False
        self._kline_warned = False
        self.response_timeout = DEFAULT_RESPONSE_TIMEOUT
        self.connectionStatus = False
        options.port_speed = rate

        try:
            self.lib = self.open_lib(portName)
            self.lib.open()
        except J2534Error as exc:
            options.elm_failed = True
            options.last_error = str(exc)
            return

        self._open_logs()
        self.lastCMDtime = 0
        options.elm_failed = False
        options.last_error = ""
        self.connectionStatus = True

    # ---- housekeeping ------------------------------------------------------
    # The macro plugin (ElmLog) swaps self.lf / self.vf at run time and closes the files when
    # the macro ends, possibly while another thread is mid-write. Take a local reference and
    # never let a closed/replaced handle raise into the UI.
    def _write_lf(self, text):
        handle = self.lf
        if handle != 0:
            try:
                handle.write(text)
                handle.flush()
            except (ValueError, OSError, AttributeError):
                pass

    def _write_vf(self, text):
        handle = self.vf
        if handle != 0:
            try:
                handle.write(text)
                handle.flush()
            except (ValueError, OSError, AttributeError):
                pass

    def _open_logs(self):
        Path(get_logs_dir()).mkdir(parents=True, exist_ok=True)
        if len(options.log) > 0:
            self.lf = open(os.path.join(get_logs_dir(), "elm_" + options.log + ".txt"), "at", encoding="utf-8")
            self.vf = open(os.path.join(get_logs_dir(), "ecu_" + options.log + ".txt"), "at", encoding="utf-8")
            self.vf.write("# TimeStamp;Address;Command;Response;Error\n# "
                          + datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "\n")

    def _close_channel(self):
        if self.lib is not None and self.channel is not None:
            try:
                if self.filter_id is not None:
                    self.lib.stop_filter(self.channel, self.filter_id)
                self.lib.disconnect(self.channel)
            except Exception:
                pass
        self.channel = None
        self.filter_id = None
        self._chan_cfg = None
        self._ids = None

    def _close_sniffer(self):
        if self.lib is not None and self._sniff_channel is not None:
            try:
                if self._sniff_filter is not None:
                    self.lib.stop_filter(self._sniff_channel, self._sniff_filter)
                self.lib.disconnect(self._sniff_channel)
            except Exception:
                pass
        self._sniff_channel = None
        self._sniff_filter = None
        self._sniffing = False

    def __del__(self):
        try:
            self._close_sniffer()
            self._close_channel()
            if self.lib is not None:
                self.lib.close()
        except Exception:
            pass

    def connectionStat(self):
        return bool(self.connectionStatus and self.lib is not None and self.lib.is_open)

    def get_voltage(self):
        """Battery voltage in volts (READ_VBATT), handy for a connection check."""
        return self.lib.read_vbatt_mv() / 1000.0

    # ---- ELM-specific commands are swallowed --------------------------------
    def send_raw(self, command):
        # Raw ELM-style commands (e.g. "_ATxx" lines of the macro plugin) mean nothing to J2534;
        # say so instead of pretending they were executed. "OK" stays in the text for callers
        # that only test for it.
        return "OK (ELM command ignored by the J2534 backend)"

    def send_cmd(self, command):
        command = command.upper()
        if command[:2] in ("AT", "ST"):
            return "OK"  # ELM/STN configuration -- meaningless for J2534
        if self.currentprotocol == "iso":
            return self.send_kline(command)
        if self.currentprotocol != "can":
            return "WRONG RESPONSE"
        return self.send_can(command)

    def start_session_can(self, start_session):
        """Same as ELM.start_session_can(), but without ELM.cmd()'s keep-alive duplicate.

        ELM.cmd() re-sends startSession when lastCMDtime is old (it is 0 right after init_can()),
        so every first session request used to go out twice - harmless on a live ECU, but it
        doubled the waiting time on every silent address during a scan.
        """
        self.startSession = start_session
        self.lastCMDtime = options.dtt4all_time()
        return self.cmd(self.startSession).startswith('50')

    def set_can_timeout(self, value):
        # ELM: "AT ST nn" (0 = automatic). Here: how long to wait for the first response frame.
        self.response_timeout = value / 1000.0 if value and value > 0 else DEFAULT_RESPONSE_TIMEOUT

    def close_protocol(self):
        with self._lock:
            self._stop_kline()

    # ---- CAN ----------------------------------------------------------------
    def init_can(self):
        with self._lock:
            self._stop_kline()
        self.currentprotocol = "can"
        self.currentaddress = "7e0"
        self.startSession = ""
        self.lastCMDtime = 0
        self.l1_cache = {}
        tmstr = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        self._write_lf('#' * 60 + "\n# [" + tmstr + "] Init CAN (J2534)\n" + '#' * 60 + "\n")

    @staticmethod
    def _resolve_ids(addr, ecu):
        # Copied 1:1 from ELM.set_can_addr -- candidate for a shared helper in elm.py.
        # Uses module attributes (elm_mod.dnat) in case other code rebinds them.
        dnat, snat = elm_mod.dnat, elm_mod.snat
        dnat_ext, snat_ext = elm_mod.dnat_ext, elm_mod.snat_ext
        if 'idTx' in ecu and 'idRx' in ecu:
            return ecu['idTx'], ecu['idRx']
        if addr in dnat and addr in snat:
            return dnat[addr], snat[addr]
        if addr in dnat_ext and addr in snat_ext:
            return dnat_ext[addr], snat_ext[addr]
        if elm_mod.get_can_addr(addr) is not None and elm_mod.get_can_addr_snat(addr) is not None:
            return elm_mod.get_can_addr(addr), elm_mod.get_can_addr_snat(addr)
        if elm_mod.get_can_addr_ext(addr) is not None and elm_mod.get_can_addr_snat_ext(addr) is not None:
            return elm_mod.get_can_addr_ext(addr), elm_mod.get_can_addr_snat_ext(addr)
        return 'undefined', 'undefined'

    def _ensure_channel(self, baud, ext29):
        cfg = (baud, ext29)
        if self.channel is not None and self._chan_cfg == cfg:
            return
        self._close_channel()
        self.channel = self.lib.connect(ISO15765, CAN_29BIT_ID if ext29 else 0, baud)
        self._chan_cfg = cfg
        # equivalent of ELM "AT FC SD 30 00 00": BS=0, STmin=0
        self.lib.set_config(self.channel, {ISO15765_BS: 0, ISO15765_STMIN: 0})
        # optional bit timing, one parameter per call so that a refusal cannot affect the rest
        applied = []
        for name, param in (("SAMPLE_POINT", BIT_SAMPLE_POINT), ("SJW", SYNC_JUMP_WIDTH)):
            value = _env_int("DDT4ALL_J2534_" + name)
            if value is None:
                continue
            try:
                self.lib.set_config(self.channel, {param: value})
                applied.append("%s=%d%%" % (name, value))
            except J2534Error as exc:
                print(_("J2534: driver refused %(name)s: %(error)s") % {"name": name, "error": exc})
        print(_("J2534 channel: %(baud)d bps, 29-bit=%(ext)s, padding=%(pad)s %(timing)s")
              % {"baud": baud, "ext": ext29, "pad": USE_PADDING, "timing": " ".join(applied)})

    def _ensure_filter(self, TXa, RXa, ext29):
        if self.filter_id is not None and self._ids == (TXa, RXa):
            return
        if self.filter_id is not None:
            self.lib.stop_filter(self.channel, self.filter_id)
            self.filter_id = None
        flags = (ISO15765_FRAME_PAD if USE_PADDING else 0) | (CAN_29BIT_ID if ext29 else 0)
        self._tx_id = int(TXa, 16)
        self._tx_flags = flags
        self.filter_id = self.lib.start_flow_filter(self.channel, int(RXa, 16), self._tx_id, flags)
        self._ids = (TXa, RXa)

    def set_can_addr(self, addr, ecu, canline=0):
        with self._lock:
            return self._set_can_addr(addr, ecu, canline)

    def _set_can_addr(self, addr, ecu, canline=0):
        if self.currentprotocol == "can" and self.currentaddress == addr and self.canline == canline:
            return

        if canline == -1:
            canline = 0

        self._write_lf('#' * 60 + "\n# Connect to: [" + elm_mod.clean_bytestring(
            ecu['ecuname']) + "] Addr: " + addr + "\n" + '#' * 60 + "\n")

        self.currentprotocol = "can"
        self.currentaddress = addr
        self.startSession = ""
        self.lastCMDtime = 0
        self.l1_cache = {}
        self.canline = canline

        TXa, RXa = self._resolve_ids(addr, ecu)
        ext29 = len(RXa) == 8
        self._write_lf("# CAN ids: %s / %s\n" % (TXa, RXa))

        brp = str(ecu.get('brp', '0')) if hasattr(ecu, 'get') else '0'
        if canline == 2:
            baud = 250000
        elif canline == 1:
            baud = 500000
        else:
            # TODO: "double BRP" ECUs (brp contains both 0 and 1) are probed on the ELM
            # path (250k first, fall back to 500k). Here we simply assume 500k.
            baud = 250000 if ('1' in brp and '0' not in brp) else 500000

        self.response_timeout = DEFAULT_RESPONSE_TIMEOUT
        if options.cantimeout > 0:
            self.set_can_timeout(options.cantimeout)

        try:
            self._ensure_channel(baud, ext29)
            self._ensure_filter(TXa, RXa, ext29)
            self._last_setup = (TXa, RXa, baud, ext29)
        except (J2534Error, ValueError) as exc:
            options.last_error = str(exc)
            print(_("J2534 channel setup failed: ") + str(exc))

        return TXa, RXa

    def _log_ecu(self, command, result, errorstr):
        addr = self.currentaddress
        if addr in elm_mod.dnat_ext and len(addr) == 8:
            addr = elm_mod.dnat_ext[addr]
        elif addr in elm_mod.dnat:
            addr = elm_mod.dnat[addr]
        tmstr = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self._write_vf(tmstr + ";" + addr + ";" + command + ";" + result + ";" + errorstr + "\n")

    def send_can(self, command):
        with self._lock:
            return self._send_can(command)

    def _restore_channel(self):
        TXa, RXa, baud, ext29 = self._last_setup
        try:
            self._ensure_channel(baud, ext29)
            self._ensure_filter(TXa, RXa, ext29)
        except (J2534Error, ValueError) as exc:
            options.last_error = str(exc)

    def _wait_response(self, sid, expected_pos, tb):
        """Read until the matching positive / negative response arrives; None on timeout."""
        deadline = tb + self.response_timeout
        while options.dtt4all_time() < deadline:
            msg = self.lib.read(self.channel, 100)
            if msg is None:
                continue
            status = msg.RxStatus
            if status & (TX_MSG_TYPE | TX_INDICATION):
                continue  # our own frames
            if status & START_OF_MESSAGE:
                # first frame of a multi-frame response has started: give it time to finish
                deadline = max(deadline, options.dtt4all_time() + 1.0)
                continue
            data = bytes(msg.Data[:msg.DataSize])
            data = data[4:] if self._kline is None else kline_payload(data, self._kline[0])
            if not data:
                continue
            if data[0] == 0x7F and len(data) >= 3 and data[1] == sid:
                if data[2] == 0x78:  # responsePending -- keep waiting
                    deadline = options.dtt4all_time() + self.portTimeout
                    continue
                return data
            if data[0] == expected_pos:
                return data
            # anything else (e.g. periodic broadcasts on the ECU's TX id) is ignored
        return None

    def _is_ready(self):
        if self.channel is None and self._last_setup is not None and not self._sniffing:
            self._restore_channel()  # e.g. after the CAN sniffer released the bus
        return self.channel is not None and self.filter_id is not None

    def _exchange(self, payload):
        """Send a request, return the bytes of its response or None."""
        self.lib.clear_rx(self.channel)
        start = options.dtt4all_time()
        self.lib.write(self.channel, self._tx_id, payload, self._tx_flags)
        return self._wait_response(payload[0], (payload[0] + 0x40) & 0xFF, start)

    def _is_lost(self, exc):
        return exc.code == ERR_DEVICE_NOT_CONNECTED

    def _transact(self, command, is_ready, exchange):
        """Send one request. Returns the bytes of its response, or a text as ELM.send_can():
        'WRONG RESPONSE', '' (no data)..."""
        command = command.strip().replace(' ', '').upper()
        if len(command) == 0:
            return
        if len(command) % 2 != 0:
            return "ODD ERROR"
        if not all(c in string.hexdigits for c in command):
            return "HEX ERROR"
        if options.simulation_mode:
            return ""
        if not is_ready():
            return ""

        payload = bytes.fromhex(command)
        tb = options.dtt4all_time()
        tmstr = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self._write_lf("> [" + tmstr + "] Request: " + command + "\n")

        try:
            result = exchange(payload)
        except self.errors as exc:
            options.last_error = str(exc)
            self._write_lf("< Error: " + str(exc) + "\n")
            self.error_can += 1
            if self._is_lost(exc):
                # makes ParamWidget.sendElm() notice the loss and call reconnect_elm()
                self.connectionStatus = False
            return "WRONG RESPONSE"

        roundtrip = options.dtt4all_time() - tb
        self.screenRefreshTime += roundtrip
        self.response_time = ((self.response_time * 9) + roundtrip) / 10

        if result is None:
            self.error_timeout += 1
            self._write_lf("< [" + str(round(roundtrip, 3)) + "] Response: TIMEOUT\n")
            return ""

        hexstr = ' '.join('%02X' % b for b in result)
        self._write_lf("< [" + str(round(roundtrip, 3)) + "] Response: " + hexstr + "\n")
        return result

    def _send_can(self, command):
        """Send one UDS request, return the same string formats as ELM.send_can():
        'XX XX XX' (positive), 'NR:xx:text', 'WRONG RESPONSE' or '' (no data)."""
        result = self._transact(command, self._is_ready, self._exchange)
        if not isinstance(result, bytes):
            return result

        hexstr = ' '.join('%02X' % b for b in result)
        if result[0] == 0x7F:
            nrc = "%02X" % result[2]
            if nrc in negrsp:
                self._log_ecu(command, hexstr, negrsp[nrc])
                return "NR:" + nrc + ":" + negrsp[nrc]
            return "WRONG RESPONSE"
        return hexstr

    # ---- K-line (KWP2000) ----------------------------------------------------------
    def _warn_kline(self):
        self.kline_error = _(self.kline_message)
        if self._kline_warned:
            return
        self._kline_warned = True
        message = _(self.kline_message)
        print(message)
        try:
            options.main_window.logview.append("<font color=red>" + message + "</font>")
        except Exception:
            pass

    def init_iso(self):
        with self._lock:
            self._stop_kline()
        self.currentprotocol = ""
        self.currentaddress = ""
        self.startSession = ""

    def _stop_kline(self):
        """End the communication with the ECU and release the K-line, if it is in use."""
        if self._kline is None:
            return
        if self.channel is not None:
            try:
                self.lib.write_kline(self.channel, kline_message_bytes(self._kline[0], STOP_COMMUNICATION))
                self.lib.read(self.channel, 300)
            except J2534Error:
                pass  # the ECU ends it alone after 5 seconds
        self._close_channel()
        self._kline = None
        self.busLoad = 0

    def set_iso_addr(self, addr, ecu):
        """Same as ELM.set_iso_addr(): False when the ECU does not answer."""
        if not self.has_kline:
            self._warn_kline()
            return False
        with self._lock:
            if self.currentprotocol == "iso" and self.currentaddress == addr and self.channel is not None:
                return True
            self._stop_kline()
            self._write_lf('#' * 60 + "\n# Connect to: [" + elm_mod.clean_bytestring(
                ecu['ecuname']) + "] Addr: " + addr + " Protocol: KWP2000\n" + '#' * 60 + "\n")
            self.currentprotocol = ""
            self.currentaddress = ""
            self.failed_address = addr
            self.startSession = ""
            self.lastCMDtime = 0
            self.rsp_cache = {}
            self._kline = (int(addr, 16), not options.opt_si, ecu)
            if not self._open_kline():
                self._kline = None
                return False
            self.busLoad = elm_mod.kline_delay(ecu)
            self.currentprotocol = "iso"
            self.currentaddress = addr
            return True

    def _open_kline(self):
        """Connect the K-line and wake up the ECU: the initialisation of its file, then the other one."""
        address, fast, ecu = self._kline
        self.kline_error = ""
        self._close_channel()
        try:
            self.channel = self.lib.connect(ISO14230, 0, KLINE_BAUD)
            self.filter_id = self.lib.start_kline_filter(self.channel)
            byte_delay = ecu.get('byteDelay', 0)
            if byte_delay > KLINE_BYTE_DELAY:
                try:
                    self.lib.set_config(self.channel, {P4_MIN: byte_delay * 2})
                except J2534Error as exc:
                    print(_("J2534: driver refused %(name)s: %(error)s") % {"name": "P4_MIN", "error": exc})
            for fast_init in (fast, not fast):
                try:
                    if fast_init:
                        self.lib.fast_init(self.channel, kline_message_bytes(address, START_COMMUNICATION))
                    else:
                        self.lib.five_baud_init(self.channel, address)
                    self._write_lf("# %s init: OK\n" % ("Fast" if fast_init else "5 baud"))
                    return True
                except J2534Error as exc:
                    if exc.code not in (ERR_FAILED, ERR_TIMEOUT, ERR_BUFFER_EMPTY):
                        raise
                    self._write_lf("# %s init: %s\n" % ("Fast" if fast_init else "5 baud", exc))
            self.kline_error = _("The ECU does not answer on the K-line (pin 7 of the socket): check that the ignition is on")
        except J2534Error as exc:
            self.kline_error = options.last_error = str(exc)
            self._write_lf("# Error: %s\n" % exc)
            print(_("J2534 channel setup failed: ") + str(exc))
            if self._is_lost(exc):
                self.connectionStatus = False
        self._close_channel()
        return False

    def _is_kline_ready(self):
        if self._kline is None or self._sniffing:
            return False
        return self.channel is not None or self._open_kline()  # the CAN sniffer releases the channel

    def _exchange_kline(self, payload):
        self.lib.clear_rx(self.channel)
        start = options.dtt4all_time()
        self.lib.write_kline(self.channel, kline_message_bytes(self._kline[0], payload))
        timeout = self.response_timeout
        self.response_timeout = max(timeout, self._kline[2].get('replyTimeout', 0) / 1000.0)
        try:
            return self._wait_response(payload[0], (payload[0] + 0x40) & 0xFF, start)
        finally:
            self.response_timeout = timeout

    def send_kline(self, command):
        """Same replies as the ELM on the K-line: the echo of the request, then the response."""
        command = command.strip().replace(' ', '')
        if len(command) > 2 * 0xFF:
            return "WRONG RESPONSE"
        with self._lock:
            result = self._transact(command, self._is_kline_ready, self._exchange_kline)
        if isinstance(result, bytes):
            result = ' '.join('%02X' % b for b in result)
        elif result and result.startswith("WRONG"):
            return result
        return command + "\n" + (result or "NO DATA")

    def set_iso8_addr(self, addr, ecu):
        self._warn_kline()
        return False

    # ---- CAN sniffer ---------------------------------------------------------------
    def init_can_sniffer(self, filter_addr, br):
        """Called by SnifferThread before monitoring. Releases the ISO15765 channel and opens a
        raw CAN channel; the ISO15765 channel is restored lazily by the next request."""
        if options.simulation_mode:
            return
        with self._lock:
            self._close_sniffer()
            self._close_channel()
            baud = 250000 if br == 250000 else 500000
            try:
                self._sniff_channel = self.lib.connect(CAN, 0, baud)
                if filter_addr:
                    can_id, mask = int(str(filter_addr)[-3:], 16), 0x7FF  # like "AT CRA xxx"
                else:
                    can_id, mask = 0, 0
                self._sniff_filter = self.lib.start_pass_filter(self._sniff_channel, mask, can_id, CAN)
                self._sniffing = True
            except (J2534Error, ValueError) as exc:
                options.last_error = str(exc)
                print(_("J2534 sniffer setup failed: ") + str(exc))
                self._close_sniffer()

    def monitor_can_bus(self, callback):
        """Blocks until `monitorstop` is set; calls callback(<frame data as hex string>)."""
        if options.simulation_mode or self._sniff_channel is None:
            time.sleep(0.1)  # SnifferThread calls this in a loop: never spin
            return
        try:
            while not self.monitorstop:
                msg = self.lib.read(self._sniff_channel, 100)
                if msg is None:
                    continue
                if msg.RxStatus & (TX_MSG_TYPE | TX_INDICATION) or msg.DataSize <= 4:
                    continue
                callback(bytes(msg.Data[4:msg.DataSize]).hex().upper())
        except J2534Error as exc:
            options.last_error = str(exc)
            time.sleep(0.1)
        finally:
            if self.monitorstop:
                self._close_sniffer()
