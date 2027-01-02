"""DERELEK USB-DIAG3 in its native mode (USB id 0DAA:109A, no serial port) -- CAN only.

Status: NOT tested on a real box yet. The protocol was read from the firmware which DDT2000
loads into the box, and checked with an emulator only.

The box runs blocks of 16-byte records, each one sending or receiving one CAN frame, and returns
the block with the status of every record. ISO-TP is done here. UsbDiag3Lib has the interface of
J2534Lib, so J2534Device does all the rest.

The firmware belongs to DDT2000 and is not part of DDT4All: it is read from the user's own
DevDiagFirmware.xml. It goes to the working memory of the box, and is gone when it is unplugged.
"""

import ctypes
import os
import sys
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import SimpleNamespace

import ddt4all.options as options
from ddt4all.core.j2534.j2534_device import CAN, CAN_29BIT_ID, ERR_DEVICE_NOT_CONNECTED, J2534Device, J2534Error
from ddt4all.file_manager import get_config_dir

_ = options.translator('ddt4all')
N_ = options.N_

PORT = "USB-DIAG3"  # what the list of ports gives instead of a COM port
DESCRIPTION = "DERLEK USB-DIAG3"
VENDOR_ID, PRODUCT_ID = 0x0DAA, 0x109A
FIRMWARE_FILE = "DevDiagFirmware.xml"

# Endpoints
DATA_OUT, DATA_IN = 0x04, 0x82

# Vendor requests
LOAD_MEMORY = 0xA0      # of every EZ-USB controller
WRITE_MEMORY = 0xB0     # of the firmware
CAN_SPACE = 4
RESET_ADDRESS = 0xE600  # bit 0 holds the processor in reset
CHUNK = 512
MEMORY_SIZE = 0x4000
START_TIME = 3.0

# Records
RECORD = 16
MAX_RECORDS = 32
QUERY, SEND, LISTEN, RECEIVE, DELAY = 0x00, 0x02, 0x07, 0x09, 0x11
DONE, BUSY, RECEIVE_TIMEOUT = 0x7F, 0x80, 0x82
STATUS = {0x80: "busy", 0x81: "frame not sent, no acknowledgement on the bus", 0x82: "no frame received",
          0x83: "frame too short", 0xFB: "command not allowed now", 0xFE: "unknown command"}

# Registers 0x3F and 0x4F of the Intel 82527 CAN controller
BIT_TIMING = {125000: (0xC3, 0x49), 250000: (0x41, 0x2B), 500000: (0x40, 0x1C), 1000000: (0x40, 0x23)}

ISO_CHANNEL, RAW_CHANNEL = 1, 2


# ---- USB --------------------------------------------------------------------------

class SetupPacket(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("RequestType", ctypes.c_ubyte), ("Request", ctypes.c_ubyte), ("Value", ctypes.c_ushort),
                ("Index", ctypes.c_ushort), ("Length", ctypes.c_ushort)]


class GUID(ctypes.Structure):
    _fields_ = [("Data", ctypes.c_ubyte * 16)]


def _windows_instances():
    """USB instance ids of the boxes plugged in now."""
    cfgmgr = ctypes.WinDLL("cfgmgr32")
    length, flags = ctypes.c_ulong(0), 0x101  # of one enumerator, present
    if cfgmgr.CM_Get_Device_ID_List_SizeW(ctypes.byref(length), ctypes.c_wchar_p("USB"), flags) or not length.value:
        return []
    buffer = ctypes.create_unicode_buffer(length.value)
    if cfgmgr.CM_Get_Device_ID_ListW(ctypes.c_wchar_p("USB"), buffer, length, flags):
        return []
    name = "VID_%04X&PID_%04X" % (VENDOR_ID, PRODUCT_ID)
    return [i for i in ctypes.wstring_at(buffer, length.value).split("\0") if name in i.upper()]


def _windows_path(instance):
    """Path to open a box with, None if its driver gives none."""
    import uuid
    import winreg
    guids = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            "SYSTEM\\CurrentControlSet\\Enum\\%s\\Device Parameters" % instance) as key:
            # The driver of DDT2000 and the one of Zadig do not have the same identifier
            for name in ("DeviceInterfaceGUIDs", "DeviceInterfaceGUID"):
                try:
                    value = winreg.QueryValueEx(key, name)[0]
                    guids += [value] if isinstance(value, str) else value
                except OSError:
                    pass
    except OSError:
        return None
    cfgmgr = ctypes.WinDLL("cfgmgr32")
    for text in guids:
        try:
            guid = GUID.from_buffer_copy(uuid.UUID(text).bytes_le)
        except ValueError:
            continue
        length, device = ctypes.c_ulong(0), ctypes.c_wchar_p(instance)
        if cfgmgr.CM_Get_Device_Interface_List_SizeW(ctypes.byref(length), ctypes.byref(guid), device, 0):
            continue
        buffer = ctypes.create_unicode_buffer(max(length.value, 1))
        if not cfgmgr.CM_Get_Device_Interface_ListW(ctypes.byref(guid), device, buffer, length, 0) and buffer.value:
            return buffer.value
    return None


def is_plugged():
    """True if a box is plugged in. On macOS, only for the main thread (libusb)."""
    try:
        if sys.platform == "win32":
            return bool(_windows_instances())
        return _find_libusb() is not None
    except Exception:
        return False


def _find_libusb():
    from ddt4all.core.usbdevice.usb_can import _get_libusb_backend
    import usb.core
    backend = _get_libusb_backend()
    return usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID, backend=backend) if backend else None


class WinUsbPipes:
    """The box through the WinUSB driver, which is part of Windows."""

    def __init__(self):
        self.file = self.usb = None

    def open(self):
        instances = _windows_instances()
        if not instances:
            raise J2534Error(_("USB-DIAG3 not found: is it plugged in?"), ERR_DEVICE_NOT_CONNECTED)
        path = next(filter(None, map(_windows_path, instances)), None)
        if path is None:
            raise J2534Error(_("The USB-DIAG3 needs the WinUSB driver: install it with Zadig"))
        handle, dword, ubyte, pointer = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_ubyte, ctypes.c_void_p
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, dword, dword, pointer, dword, dword, handle]
        self.kernel.CreateFileW.restype = handle
        self.kernel.CloseHandle.argtypes = [handle]
        self.lib = ctypes.WinDLL("winusb", use_last_error=True)
        for name, arguments in (("Initialize", [handle, pointer]), ("Free", [handle]),
                                ("ControlTransfer", [handle, SetupPacket, pointer, dword, pointer, pointer]),
                                ("ReadPipe", [handle, ubyte, pointer, dword, pointer, pointer]),
                                ("WritePipe", [handle, ubyte, pointer, dword, pointer, pointer]),
                                ("ResetPipe", [handle, ubyte]),
                                ("SetPipePolicy", [handle, ubyte, dword, dword, pointer])):
            getattr(self.lib, "WinUsb_" + name).argtypes = arguments
        # Read and write, shared, existing, overlapped (required by WinUSB)
        file = self.kernel.CreateFileW(path, 0xC0000000, 3, None, 3, 0x40000000, None)
        if file == ctypes.c_void_p(-1).value:
            raise J2534Error(_("The USB-DIAG3 cannot be opened, is another program using it?") + " " + self._error())
        self.file = file
        usb = ctypes.c_void_p()
        if not self.lib.WinUsb_Initialize(self.file, ctypes.byref(usb)):
            error = self._error()
            self.close()
            raise J2534Error(_("The USB-DIAG3 needs the WinUSB driver: install it with Zadig") + " (" + error + ")")
        self.usb = usb

    @staticmethod
    def _error():
        return ctypes.FormatError(ctypes.get_last_error()).strip()

    def _check(self, done):
        if not done:
            raise OSError(self._error())

    def _timeout(self, endpoint, milliseconds):
        value = ctypes.c_uint32(milliseconds)
        self._check(self.lib.WinUsb_SetPipePolicy(self.usb, endpoint, 3, 4, ctypes.byref(value)))

    def control(self, request, value, index, data):
        count = ctypes.c_uint32(0)
        packet = SetupPacket(0x40, request, value, index, len(data))
        self._check(self.lib.WinUsb_ControlTransfer(self.usb, packet, ctypes.create_string_buffer(data, len(data)),
                                                    len(data), ctypes.byref(count), None))

    def reset(self, endpoint):
        self._check(self.lib.WinUsb_ResetPipe(self.usb, endpoint))

    def write(self, endpoint, data):
        count = ctypes.c_uint32(0)
        self._timeout(endpoint, 2000)
        self._check(self.lib.WinUsb_WritePipe(self.usb, endpoint, ctypes.create_string_buffer(data, len(data)),
                                              len(data), ctypes.byref(count), None))

    def read(self, endpoint, length, timeout):
        count, buffer = ctypes.c_uint32(0), ctypes.create_string_buffer(length)
        self._timeout(endpoint, timeout)
        self._check(self.lib.WinUsb_ReadPipe(self.usb, endpoint, buffer, length, ctypes.byref(count), None))
        return buffer.raw[:count.value]

    def close(self):
        if self.usb is not None:
            self.lib.WinUsb_Free(self.usb)
        if self.file is not None:
            self.kernel.CloseHandle(self.file)
        self.file = self.usb = None


class LibUsbPipes:
    """The box through libusb: Linux and macOS."""

    def __init__(self):
        self.device = None

    def open(self):
        device = _find_libusb()
        if device is None:
            raise J2534Error(_("USB-DIAG3 not found: is it plugged in?"), ERR_DEVICE_NOT_CONNECTED)
        try:
            device.set_configuration()
        except OSError as exc:  # usb.core.USBError, for example without the permission
            raise J2534Error("USB-DIAG3: %s" % exc)
        self.device = device

    def control(self, request, value, index, data):
        self.device.ctrl_transfer(0x40, request, value, index, data, 2000)

    def reset(self, endpoint):
        self.device.clear_halt(endpoint)

    def write(self, endpoint, data):
        self.device.write(endpoint, data, 2000)

    def read(self, endpoint, length, timeout):
        return bytes(self.device.read(endpoint, length, timeout))

    def close(self):
        if self.device is not None:
            import usb.util
            usb.util.dispose_resources(self.device)
        self.device = None


# ---- firmware ---------------------------------------------------------------------

def firmware_folders():
    """Where the firmware file is looked for, the one to copy it to first.
    The path chosen by the user comes first, then the automatic locations."""
    folders = []
    configured = options.configuration.get("firmware_path", "")
    if configured:
        folders.append(Path(configured))
    folders += [Path(get_config_dir()), Path(".")]
    database = options.configuration.get("database_path", "")
    if database:
        folders += [Path(database)] + list(Path(database).parents)[:2]
    for name in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(name):
            folders.append(Path(os.environ[name]) / "DDT2000")
    return folders


def read_firmware():
    """The image for the CAN buses, from address 0."""
    path = next((f / FIRMWARE_FILE for f in firmware_folders() if (f / FIRMWARE_FILE).is_file()), None)
    if path is None:
        raise J2534Error(_("The USB-DIAG3 needs the file %(file)s of DDT2000. Copy it to: %(folder)s")
                         % {"file": FIRMWARE_FILE, "folder": firmware_folders()[0]})
    memory = bytearray()
    try:
        for model in ElementTree.parse(str(path)).getroot().findall("d"):
            ids = [(model.findtext(name) or "").strip().upper() for name in ("vid", "pid")]
            if ids != ["%04X" % VENDOR_ID, "%04X" % PRODUCT_ID]:
                continue
            for part in model.findall("Download[@name='CAN']/Bytes[@type='code']"):
                start, data = int(part.get("at"), 16), bytes.fromhex("".join((part.text or "").split()))
                if not 0 <= start <= MEMORY_SIZE - len(data):
                    raise ValueError(start)
                memory.extend(bytes(max(0, start + len(data) - len(memory))))
                memory[start:start + len(data)] = data
    except (OSError, ElementTree.ParseError, TypeError, ValueError):
        memory = b""
    if not memory:
        raise J2534Error(_("No valid firmware for the USB-DIAG3 in: %s") % path)
    return bytes(memory)


# ---- protocol ---------------------------------------------------------------------

def _record(command, can_id=None, extended=False, data=None, minimum=0):
    """One record for the first CAN bus. The identifier is written as the 82527 registers hold it."""
    record = bytearray(RECORD)
    record[0] = command
    if can_id is None:
        record[7] = minimum
        return bytes(record)
    record[3:7] = (can_id << 3 if extended else can_id << 21).to_bytes(4, "big")
    record[7] = 0x04 if extended else 0
    if data is not None:  # to send
        record[7] |= len(data) << 4 | 0x08
        record[8:8 + len(data)] = data
    return bytes(record)


def _delay(milliseconds):
    return bytes([DELAY, 0]) + milliseconds.to_bytes(2, "big") + bytes(RECORD - 4)


class UsbDiag3Lib:
    """Same interface as J2534Lib, for the first CAN bus of a USB-DIAG3."""

    def __init__(self, pipes=None):
        self.pipes = pipes or (WinUsbPipes() if sys.platform == "win32" else LibUsbPipes())
        self.is_open = False
        self.tx = self.rx = None  # (identifier, 29 bits)

    def open(self):
        self.pipes.open()
        try:
            self._load(read_firmware())
            self._start_controller()
            self.is_open = True
            status = self._exchange([_record(QUERY)])[0][1]
            if status not in (DONE, BUSY):
                raise self._status_error(status)
        except OSError as exc:
            self.close()
            raise J2534Error("USB-DIAG3: %s" % exc)
        except J2534Error:
            self.close()
            raise

    def close(self):
        self.is_open = False
        self.pipes.close()

    @staticmethod
    def _status_error(status):
        return J2534Error("USB-DIAG3: " + STATUS.get(status, "status 0x%02X" % status))

    def _load(self, firmware):
        self.pipes.control(LOAD_MEMORY, RESET_ADDRESS, 0, b"\x01")
        for start in range(0, len(firmware), CHUNK):
            self.pipes.control(LOAD_MEMORY, start, 0, firmware[start:start + CHUNK])
        self.pipes.control(LOAD_MEMORY, RESET_ADDRESS, 0, b"\x00")
        # It needs a moment to start: repeat the first request until it is accepted
        deadline = time.time() + START_TIME
        while True:
            time.sleep(0.1)
            try:
                self._registers([(0x00, b"\x41")])
                break
            except OSError:
                if time.time() > deadline:
                    raise
        self.pipes.reset(DATA_OUT)
        self.pipes.reset(DATA_IN)

    def _registers(self, writes):
        for address, data in writes:
            self.pipes.control(WRITE_MEMORY, address, CAN_SPACE, data)

    def _start_controller(self):
        """Values and order of DDT2000: ports and bus, empty message objects, masks."""
        self._registers([(0x00, b"\x41"), (0x02, b"\x41"), (0x9F, b"\xFF"), (0xAF, b"\xFF"), (0xDF, b"\xFF"),
                         (0xEF, b"\xFF"), (0x2F, b"\x4A"), (0x01, b"\x07")]
                        + [(n * 0x10, b"\x55\x55" + bytes(13)) for n in range(1, 16)]
                        + [(0x00, b"\x0A"), (0x06, b"\xFF" * 2), (0x08, b"\xFF" * 4), (0x0C, bytes(4))])

    def _exchange(self, records):
        """Run records, and return them as the box answers them."""
        if not self.is_open:
            raise J2534Error("USB-DIAG3: not connected", ERR_DEVICE_NOT_CONNECTED)
        try:
            self.pipes.write(DATA_OUT, b"".join(records))
            # The box waits up to 1 s for each frame
            answer = self.pipes.read(DATA_IN, len(records) * RECORD, 2000 + 1000 * len(records))
            if len(answer) != len(records) * RECORD:
                raise OSError("%i bytes received instead of %i" % (len(answer), len(records) * RECORD))
        except OSError as exc:
            # Unplugged, or out of step: it must be opened again
            self.close()
            raise J2534Error("USB-DIAG3: %s" % exc, ERR_DEVICE_NOT_CONNECTED)
        return [answer[i:i + RECORD] for i in range(0, len(answer), RECORD)]

    def _run(self, records):
        answers = self._exchange(records)
        for answer in answers:
            if answer[1] != DONE:
                raise self._status_error(answer[1])
        return answers

    @staticmethod
    def _data(answer):
        return answer[8:8 + min(answer[7], 8)]

    # ---- interface of J2534Lib ------------------------------------------------------
    def connect(self, protocol, flags, baud):
        if baud not in BIT_TIMING:
            raise J2534Error("USB-DIAG3: no CAN speed of %s" % baud)
        btr0, btr1 = BIT_TIMING[baud]
        try:
            self._registers([(0x00, b"\x41"), (0x3F, bytes([btr0])), (0x4F, bytes([btr1])), (0x00, b"\x0A")])
        except OSError as exc:
            self.close()
            raise J2534Error("USB-DIAG3: %s" % exc, ERR_DEVICE_NOT_CONNECTED)
        return RAW_CHANNEL if protocol == CAN else ISO_CHANNEL

    def disconnect(self, channel):
        self.tx = self.rx = None

    def set_config(self, channel, params):
        pass  # the flow control sent here already has no delay

    def read_vbatt_mv(self):
        raise J2534Error(PORT)

    def start_flow_filter(self, channel, rx_id, tx_id, flags):
        extended = bool(flags & CAN_29BIT_ID)
        self.tx, self.rx = (tx_id, extended), (rx_id, extended)
        self.clear_rx(channel)
        return 1

    def start_pass_filter(self, channel, mask_id, pattern_id, protocol=CAN, flags=0):
        if not mask_id:
            raise J2534Error(_("The USB-DIAG3 receives only one CAN address at a time: choose the one to monitor"))
        self.rx = (pattern_id, bool(flags & CAN_29BIT_ID))
        self.clear_rx(channel)
        return 1

    def stop_filter(self, channel, filter_id):
        pass

    def clear_rx(self, channel):
        # Setting up the reception again forgets the frame which the box may still hold
        self._run([_record(LISTEN, *self.rx)])

    def write(self, channel, can_id, payload, flags, timeout_ms=1000, protocol=None):
        if len(payload) < 8:
            self._run([self._frame(bytes([len(payload)]) + payload)])
            return
        rest = [payload[i:i + 7] for i in range(6, len(payload), 7)]
        frames = [self._frame(bytes([0x20 | n & 0x0F]) + part) for n, part in enumerate(rest, 1)]
        records = [self._frame(bytes([0x10 | len(payload) >> 8, len(payload) & 0xFF]) + payload[:6])]
        while frames:
            # In the same block as the frame which asks for it: the box holds only one frame
            size, separation = self._flow_control(records + [_record(RECEIVE, minimum=3)])
            size = size or len(frames)
            records = []
            for frame in frames[:size]:
                records += [_delay(separation), frame] if separation else [frame]
            frames = frames[size:]
            while len(records) >= MAX_RECORDS:
                self._run(records[:MAX_RECORDS - 2])
                records = records[MAX_RECORDS - 2:]
        self._run(records)

    def _frame(self, data):
        return _record(SEND, *self.tx, data=data.ljust(8, b"\x00"))

    def _flow_control(self, records):
        """(frames allowed, 0 for all of them; milliseconds between them)"""
        for _attempt in range(10):
            flow = self._data(self._run(records)[-1])
            if flow[0] == 0x30:
                return flow[1], flow[2] if flow[2] <= 0x7F else 1
            if flow[0] != 0x31:  # wait
                break
            records = [_record(RECEIVE, minimum=3)]
        raise J2534Error("USB-DIAG3: flow control expected, %s received" % flow.hex().upper())

    def read(self, channel, timeout_ms):
        """One message, None when nothing arrived. The box always waits for about 1 s."""
        answer = self._exchange([_record(RECEIVE, minimum=1)])[0]
        if answer[1] == RECEIVE_TIMEOUT:
            return None
        if answer[1] != DONE:
            raise self._status_error(answer[1])
        frame = self._data(answer)
        if channel == RAW_CHANNEL:
            payload = frame
        elif 0 < frame[0] < len(frame):
            payload = frame[1:1 + frame[0]]
        elif frame[0] >> 4 == 1 and len(frame) == 8:
            payload = self._read_segments(frame)
        else:
            return None  # not the beginning of a message
        data = self.rx[0].to_bytes(4, "big") + payload
        return SimpleNamespace(RxStatus=0, DataSize=len(data), Data=data)

    def _read_segments(self, first):
        total, payload, sequence = (first[0] & 0x0F) << 8 | first[1], first[2:], 0
        while len(payload) < total:
            # The flow control allows as many frames as the same block receives
            count = (total - len(payload) + 6) // 7
            size = min(count, MAX_RECORDS - 1)
            flow = self._frame(bytes([0x30, 0 if size == count else size, 0]))
            for answer in self._run([flow] + [_record(RECEIVE, minimum=2)] * size)[1:]:
                frame, sequence = self._data(answer), (sequence + 1) & 0x0F
                if frame[0] != 0x20 | sequence:
                    raise J2534Error("USB-DIAG3: a frame of the answer was lost")
                payload += frame[1:]
        return payload[:total]


class UsbDiag3Device(J2534Device):
    """Drop-in replacement for ELM, for a USB-DIAG3 (`portName` and `rate` are ignored)."""

    has_kline = False
    kline_message = N_("K-line (KWP2000 / ISO8) ECUs are not supported by the USB-DIAG3 yet")

    @staticmethod
    def open_lib(portName):
        return UsbDiag3Lib()
