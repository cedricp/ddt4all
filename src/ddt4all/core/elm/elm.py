'''module contains class for working with ELM327
   version: 160829
   Modified for enhanced STN/STPX support
'''

from datetime import datetime
import glob
from pathlib import Path
import os
import platform
import serial
from serial.tools import list_ports
import socket
import string
import sys
import time
import re

from ddt4all.core.elm.constants import (
    cmdb,
    negrsp
)
from ddt4all.core.elm.device_manager import DeviceManager
from ddt4all.core.elm.port import Port
from ddt4all.core.usbdevice.usb_can import UsbCan
from ddt4all.file_manager import get_logs_dir
import ddt4all.options as options

_ = options.translator('ddt4all')

# SNAT/DNAT entries for CAN address mapping
# Fixed: Using proper hex addresses instead of string values
dnat_entries = {}  # {"E7": "7E4", "E8": "644"} # (SCRCM) Selective Catalytic Reduction Control Module | (SVS) Surround View System
snat_entries = {}  # {"E7": "7EC", "E8": "5C4"} # (SCRCM) Selective Catalytic Reduction Control Module | (SVS) Surround View System

snat = snat_entries
snat_ext = {}
dnat = dnat_entries
dnat_ext = {}

# USB port info cached by detect_usb_device() which must run on the main thread.
# libusb_init() (called by get_backend()) is not safe to call from a non-main thread
# on macOS due to IOKit restrictions and causes a SIGBUS.
# Search of the DoIP vehicles, see get_available_ports()
_doip_vehicles = {}
_doip_search_time = None
_doip_checked = {}

_usb_port_cache = None      # (port_path, descriptor, "USB", "online") or None
_usb_serial_cache = set()   # /dev paths claimed by USB detection, used to suppress duplicates
_usb_diag3_cache = False    # a USB-DIAG3 is plugged in


def detect_usb_device():
    """Detect USB OBD device and cache the result. MUST be called from the main thread."""
    global _usb_port_cache, _usb_serial_cache, _usb_diag3_cache
    from ddt4all.core.usbdiag import usbdiag_device  # lazy import: avoids a circular import
    _usb_diag3_cache = usbdiag_device.is_plugged()
    try:
        import usb.backend.libusb1
        backend = usb.backend.libusb1.get_backend()
        if backend is None:
            _usb_port_cache = None
            return
        usb_device = UsbCan()
        if not usb_device.is_init():
            _usb_port_cache = None
            return
        port_path = usb_device.descriptor
        try:
            vid = usb_device.device.idVendor
            pid = usb_device.device.idProduct
            for port_info in list_ports.comports():
                if port_info.vid == vid and port_info.pid == pid:
                    port_path = port_info.device
                    _usb_serial_cache.add(port_path)
                    break
        except Exception:
            pass
        _usb_port_cache = (port_path, usb_device.descriptor, "USB", "online")
        print(_("Found USB device:") + " %s" % usb_device.descriptor)
    except ImportError:
        _usb_port_cache = None
    except Exception as e:
        if not hasattr(detect_usb_device, '_error_shown'):
            detect_usb_device._error_shown = True
            print(_("USB device detection error:") + f" {e}")
            print(_("Note: This error does not affect serial communication or bypass cable functionality."))
        _usb_port_cache = None

def clean_bytestring(value):
    # If is bytes -> decode
    # print(repr(value), type(value))
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='ignore')
    # If is string type "b'xxxx'" -> remove prefix b''
    value = str(value)
    if value.startswith("b'") and value.endswith("'"):
        return value[2:-1]
    return value


def addr_exist(addr):
    result = True
    if addr not in dnat:
        if addr not in dnat_ext:
            result = False
    return result


def get_can_addr(txa):
    for d in dnat.keys():
        if dnat[d].upper() == txa.upper():
            return d
    return None


def get_can_addr_ext(txa):
    for d in dnat_ext.keys():
        if dnat_ext[d].upper() == txa.upper():
            return d
    return None


def get_can_addr_snat(txa):
    for d in snat.keys():
        if snat[d].upper() == txa.upper():
            return d
    return None


def get_can_addr_snat_ext(txa):
    for d in snat_ext.keys():
        if snat_ext[d].upper() == txa.upper():
            return d
    return None


def item_count(items):
    return sum(1 for _ in items)


def get_available_ports():
    """Get available serial ports with optimized status checking"""
    ports = []
    # Track serial ports already listed via USB detection to avoid duplicates
    usb_serial_ports = set()

    # It has no serial port. Windows is asked again every time: this does not use libusb
    from ddt4all.core.usbdiag import usbdiag_device  # lazy import: avoids a circular import
    if usbdiag_device.is_plugged() if sys.platform == "win32" else _usb_diag3_cache:
        ports.append((usbdiag_device.PORT, usbdiag_device.DESCRIPTION, "USB", "online"))

    # Use USB device previously detected on the main thread by detect_usb_device().
    # libusb is not safe to call from background threads on macOS, so detection is
    # deliberately deferred to the main-thread call and cached here.
    if _usb_port_cache is not None:
        ports.append(_usb_port_cache)
        usb_serial_ports.add(_usb_port_cache[0])


    # The configured DoIP vehicle, and the ones that answer on the network
    if options.configuration.get('doip_scan', True):
        target = (options.doip_target_ip, options.doip_target_port)
        found = find_doip_vehicles()
        for ip, port in dict.fromkeys([target, *found]):
            desc = f"DoIP Device - {found.get((ip, port)) or f'{ip}:{port}'}"
            status = "online" if (ip, port) in found or doip_status(ip, port) == "online" else "offline"
            ports.append((f"{ip}:{port}", desc, "DoIP", status))

    # Then check for serial ports
    try:
        portlist = list_ports.comports()

        if item_count(portlist) == 0:
            return ports if ports else []

        # Linux lists serial ports of the motherboard which often do not exist: adapters first
        iterator = sorted(portlist, key=lambda p: (p[0].startswith('/dev/ttyS') and p[2] == 'n/a', p))
        for port, desc, hwid in iterator:
            # Skip ports already listed via USB device detection (avoid duplicates)
            if port in usb_serial_ports or port in _usb_serial_cache:
                continue

            # Enhanced device identification for ELS27 and other adapters
            device_desc = desc
            desc_upper = desc.upper()

            # Direct device name detection
            if any(keyword in desc_upper for keyword in ['ELS27', 'ELM327']):
                if 'ELS27' in desc_upper:
                    device_desc = f"{desc} (ELS27 V5 Compatible)"
                else:
                    device_desc = f"{desc} (ELM327 Compatible)"
            elif any(keyword in desc_upper for keyword in ['VLINKER', 'OBDII']):
                device_desc = f"{desc} (Vlinker Compatible)"
            elif any(keyword in desc_upper for keyword in ['VGATE', 'ICAR']):
                device_desc = f"{desc} (VGate Compatible)"
            elif any(keyword in desc_upper for keyword in ['DERLEK', 'DIAG2', 'DIAG3']):
                device_desc = f"{desc} (DERLEK Compatible)"
            elif any(keyword in desc_upper for keyword in ['OBDLINK', 'SCANTOOL']):
                device_desc = f"{desc} (OBDLink Compatible)"
            # Detect common USB-to-serial chips used by ELS27 V5 and other adapters
            elif any(chip in desc_upper for chip in ['FTDI', 'FT232', 'FT231X']):
                device_desc = f"{desc} (FTDI - Possible ELS27/ELM327)"
            elif any(chip in desc_upper for chip in ['CH340', 'CH341']):
                device_desc = f"{desc} (CH340 - Possible ELS27/ELM327)"
            elif any(chip in desc_upper for chip in ['CP210', 'CP2102', 'CP2104']):
                device_desc = f"{desc} (CP210x - Possible ELS27/DERLEK)"
            elif any(chip in desc_upper for chip in ['PL2303']):
                device_desc = f"{desc} (PL2303 - Possible ELS27/DERLEK)"

            # Quick serial port availability check (only if not already checked)
            status = check_serial_port_status(port, timeout=0.05)  # Very fast timeout
            ports.append((port, device_desc, hwid, status))

    except Exception as e:
        print(_("Error detecting serial ports: %s") % e)
        # Fallback: try common port patterns
        common_ports = []
        if platform.system().lower() == 'windows':
            common_ports = [f'COM{i}' for i in range(1, 21)]
        elif platform.system().lower() == 'linux':
            common_ports = [f'/dev/ttyUSB{i}' for i in range(0, 5)] + \
                           [f'/dev/ttyACM{i}' for i in range(0, 5)] + \
                           [f'/dev/rfcomm{i}' for i in range(0, 5)]
        elif platform.system().lower() == 'darwin':
            common_ports = glob.glob('/dev/cu.*') + glob.glob('/dev/tty.*')

        for port in common_ports:
            try:
                # Test if port exists and is accessible
                test_serial = serial.Serial(port, timeout=0.05)
                test_serial.close()
                ports.append((port, _("Unknown Device"), "", "online"))
            except Exception:
                ports.append((port, _("Unknown Device"), "", "offline"))

    return ports


def find_doip_vehicles():
    """VIN of the DoIP vehicles of the network, by (ip, port). It lasts one second: asked every 10 s."""
    from ddt4all.core.doip.doip_connection import DEFAULT_PORT, DoIPConnection

    global _doip_vehicles, _doip_search_time
    if options.simulation_mode or not options.configuration.get("doip_vehicle_announcement", True):
        return {}
    if _doip_search_time is None or time.monotonic() - _doip_search_time > 10:
        try:
            found = DoIPConnection.discover()
        except OSError:  # no network
            found = []
        _doip_vehicles = {(vehicle["address"], DEFAULT_PORT): vehicle["vin"] for vehicle in found}
        _doip_search_time = time.monotonic()
    return _doip_vehicles


def doip_status(ip, port):
    """Status of the configured vehicle, only checked once: it opens a connection."""
    if options.simulation_mode:
        return "offline"
    if (ip, port) not in _doip_checked:
        _doip_checked[ip, port] = check_doip_status(ip, port, timeout=0.5)
    return _doip_checked[ip, port]


def check_doip_status(ip, port, timeout=1):
    """Check if DoIP device is online with optimized timeout"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        result = sock.connect_ex((ip, port))
        sock.close()
        return "online" if result == 0 else "offline"
    except Exception:
        return "offline"


def check_serial_port_status(port, timeout=0.1):
    """Check if serial port is accessible with optimized timeout"""
    try:
        test_serial = serial.Serial(port, timeout=timeout)
        test_serial.close()
        return "online"
    except Exception:
        return "offline"


def is_els27_device(port, timeout=2):
    """Test if a serial port has an ELS27 device with multiple baud rates"""
    test_bauds = [38400, 9600, 115200]  # Common ELS27 baud rates

    for baud in test_bauds:
        try:
            ser = serial.Serial(port, baud, timeout=timeout)

            # Clear buffers
            ser.reset_input_buffer()
            ser.reset_output_buffer()

            # Send ATZ (reset) command
            ser.write(b'ATZ\r')
            response = ser.read(100).decode('ascii', errors='ignore')
            ser.close()

            # Check for ELS27 or ELM327 response
            response_upper = response.upper()
            if any(keyword in response_upper for keyword in ['ELS27', 'ELM327', 'OBD']):
                return True, f"{response.strip()} (at {baud} baud)"

        except Exception:
            continue

    return False, "No ELS27 response at any baud rate"


def reconnect_elm():
    """Enhanced reconnection with device-specific handling"""
    if options.elm and getattr(options.elm, "is_doip_device", False) is True:
        from ddt4all.core.doip.doip_devices import DoIPDevice

        try:
            target_address = options.elm.target_address
            # A gateway refuses a tester address that is already active on another connection
            options.elm.disconnect()
            target_ip, target_port = options.port.rsplit(":", 1)
            device = DoIPDevice(target_ip, target_port)
            if device.connect():
                device.set_target_address(target_address)
                options.elm = device
                return True
            options.last_error = device.last_error
        except (ValueError, OSError) as exc:
            options.last_error = str(exc)
        return False

    if options.elm and getattr(options.elm, "is_j2534_device", False) is True:
        options.elm.__del__()  # release the device before reopening it
        device = type(options.elm)(options.port, options.port_speed, options.elm.adapter_type)
        if device.connectionStatus:
            options.elm = device
            return True
        return False

    ports = get_available_ports()
    current_adapter = "STD"
    if options.elm:
        current_adapter = options.elm.adapter_type

    # Try to reconnect to the same port first
    if options.port_name:
        for port_info in ports:
            if len(port_info) >= 4:
                port, desc, hwid, status = port_info
            elif len(port_info) >= 3:
                port, desc, hwid = port_info
                status = "unknown"
            else:
                port, desc = port_info
                hwid = ""
                status = "unknown"

            if port == options.port_name or desc == options.port_name:
                print(_("Attempting reconnection to %s") % port)
                try:
                    # Use saved settings for reconnection
                    device_key = DeviceManager.normalize_adapter_type(current_adapter)
                    saved_settings = options.get_device_settings(device_key, port)
                    speed = saved_settings.get('baudrate', options.port_speed) if saved_settings else options.port_speed

                    options.elm = ELM(port, speed, current_adapter)
                    if options.elm.connectionStatus:
                        return True
                except Exception as e:
                    print(_("Reconnection failed: %s") % e)
                    continue

    # Try other available ports
    for port_info in ports:
        if len(port_info) >= 4:
            port, desc, hwid, status = port_info
        elif len(port_info) >= 3:
            port, desc, hwid = port_info
            status = "unknown"
        else:
            port, desc = port_info
            hwid = ""
            status = "unknown"

        device_key = DeviceManager.normalize_adapter_type(current_adapter)
        saved_settings = options.get_device_settings(device_key, port)

        if saved_settings and 'baudrate' in saved_settings:
            settings = saved_settings
            print(_("Trying %(adapter)s at %(port)s with saved settings") % {"adapter": current_adapter, "port": port})
        else:
            settings = DeviceManager.get_optimal_settings(current_adapter)
            print(_("Trying %(adapter)s at %(port)s with optimal settings") % {"adapter": current_adapter, "port": port})

        try:
            options.elm = ELM(port, settings['baudrate'], current_adapter)
            if options.elm.connectionStatus:
                options.port_name = port
                options.port_speed = settings['baudrate']
                return True
        except Exception as e:
            print(_("Connection to %(port)s failed: %(error)s") % {"port": port, "error": e})
            continue

    return False


def errorval(val):
    if val in list(negrsp.keys()):
        return negrsp[val]

    return "Unregistered error"


def find_speed(port_name, speeds, adapter_type):
    """Quick search of the speed of a serial adapter: (speed, open port), or (None, None).

    The adapters which are not found here are tried again by ELM, more slowly.
    """
    port = Port(port_name, speeds[0], adapter_type)
    if port.portType != 0 and port.hdr is not None:
        return speeds[0], port  # WiFi and Bluetooth have no speed
    if port.hdr is not None:
        for speed in speeds:
            try:
                port.change_rate(speed)
            except (OSError, ValueError):  # not supported by this port
                continue
            # The first command can be mixed with the ones sent at a wrong speed
            for _attempt in range(2):
                port.clear_input()
                port.write("ATI\r")
                if re.search("ELM|OBDII", port.expect(">", 0.4).upper()):
                    port.settings["baudrate"] = speed
                    return speed, port
    port.close()
    return None, None


def is_hex(response):
    response = response.replace(" ", "")
    return bool(response) and all(c in string.hexdigits for c in response)


def is_negative(response):
    response = response.replace(" ", "")
    return response[:2] == "7F" and response[4:6] in negrsp


def is_pending(response):
    """The ECU needs more time: its real response comes later."""
    response = response.replace(" ", "")
    return len(response) == 6 and response.startswith("7F") and response.endswith("78")


# ---- times of the ECU file on the K-line, see EcuFile.kline_timing() ----
KLINE_MAX_BYTES = 8  # longest request of an ELM327
KLINE_REQUEST_DELAY = 55  # ms between a response and the next request, which the adapters already wait
ELM_TIMEOUT = 1000  # ms, AT ST FF


def kline_delay(ecu):
    """Seconds to wait before a request, for the ECUs which need more than the standard."""
    delay = ecu.get('requestDelay', 0)
    return delay / 1000.0 if delay > KLINE_REQUEST_DELAY else 0


def is_slow_ecu(ecu):
    """The adaptive timing would shorten the wait, already too short for this ECU."""
    return ecu.get('replyTimeout', 0) > ELM_TIMEOUT


class ELM:
    '''ELM327 class'''

    buff = ""
    # Address of the KWP or ISO8 ECU which did not answer, for the log
    failed_address = ""

    port = 0
    lf = 0
    vf = 0

    keepAlive = 4  # send startSession to CAN after silence if startSession defined
    busLoad = 0  # I am sure than it should be zero
    srvsDelay = 0  # the delay next command requested by service
    lastCMDtime = 0  # time when last command was sent to bus
    lastIOtime = 0  # time of the last exchange with the adapter (never reset by init_can & co)
    portTimeout = 5  # timeout of port (com or tcp)
    lateCommands = ()  # commands which timed out, their replies can still arrive
    waitLateReply = False  # the last command timed out: wait for its reply before the next command
    elmTimeout = 0  # timeout set by ATST

    # error counters
    error_frame = 0
    error_bufferfull = 0
    error_question = 0
    error_nodata = 0
    error_timeout = 0
    error_rx = 0
    error_can = 0
    canline = 0

    response_time = 0
    screenRefreshTime = 0

    buff = ""
    currentprotocol = ""
    currentsubprotocol = ""
    currentaddress = ""
    startSession = ""
    lastinitrsp = ""
    adapter_type = "STD"  # ELM adapter type: STD, OBDLINK, etc.

    rsp_cache = {}
    l1_cache = {}

    ATR1 = True
    ATCFC0 = False

    portName = ""

    lastMessage = ""
    monitorstop = False

    connectionStatus = False

    def __init__(self, portName, rate, adapter_type, maxspeed="No"):
        self.adapter_type = adapter_type
        options.port_speed = rate
        self.stpx_enabled = False  # Initialize STPX mode flag
        self.can_speed_cache = {}  # CAN TX id -> confirmed brp ('1' = 250K, '0' = 500K)
        # Build speed list: user's chosen rate first, then common fallbacks.
        # dict.fromkeys preserves order and removes duplicates (e.g. when rate == 38400).
        _speed_candidates = list(dict.fromkeys([int(rate), 38400, 115200, 230400, 57600, 9600, 500000, 1000000, 2000000]))

        found_port = None
        if not options.simulation_mode:
            found_speed, found_port = find_speed(portName, _speed_candidates, adapter_type)
            if found_port:
                _speed_candidates.remove(found_speed)
                _speed_candidates.insert(0, found_speed)

        for speed in _speed_candidates:
            print(_("Trying to open port ") + "%s @ %i" % (portName, speed))

            if not options.simulation_mode:
                self.port = found_port or Port(portName, speed, self.adapter_type)
                found_port = None
                # Check if port initialization was successful
                if not hasattr(self.port, 'hdr') or self.port.hdr is None:
                    options.elm_failed = True
                    options.last_error = _("Port initialization failed")
                    self.connectionStatus = False
                    self.__del__()
                    continue

            if options.elm_failed:
                self.connectionStatus = False
                self.__del__()
                # Try one other speed ...
                continue

            options.port_speed = speed

            Path(get_logs_dir()).mkdir(parents=True, exist_ok=True)

            if len(options.log) > 0:
                self.lf = open(os.path.join(get_logs_dir(), "elm_" + options.log + ".txt"), "at", encoding="utf-8")
                self.vf = open(os.path.join(get_logs_dir(), "ecu_" + options.log + ".txt"), "at", encoding="utf-8")
                now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.lf.write("\n" + "#" * 60 + "\n# [" + now + "] Connection @ %i\n" % speed + "#" * 60 + "\n")
                self.vf.write("# TimeStamp;Address;Command;Response;Error\n# " + now + "\n")

            self.lastCMDtime = 0
            self.ATCFC0 = options.opt_cfc0

            # Purge unread data - only if port is valid
            if (self.port is not None and
                    hasattr(self.port, 'expect') and
                    hasattr(self.port, 'connectionStatus') and
                    self.port.connectionStatus):
                if getattr(self.port, "portType", 0) == 1:
                    try:
                        self.port.write(b"\r")
                        self.port.expect(">", time_out=0.5)
                    except Exception:
                        pass
                else:
                    self.port.expect(">", time_out=1)
                res = self.send_raw("ATZ")
            else:
                options.elm_failed = True
                options.last_error = _("Port connection failed - port object is invalid")
                self.__del__()
                continue

            # PIC_ELM_ATI_DETECTION_FIX: identify generic ELM adapters with ATI, not only ATZ.
            # Some PIC18F25K80 firmware echoes ATZ without returning its banner.
            previous_probe_timeout = self.portTimeout
            try:
                self.portTimeout = 2.0 if speed == int(rate) else 0.75
                ati_rsp = self.send_raw("ATI")
                identity = (clean_bytestring(res) + "\n" + clean_bytestring(ati_rsp)).upper()
                if "ELM" not in identity and "OBDII" not in identity:
                    at1_rsp = self.send_raw("AT@1")
                    identity += "\n" + clean_bytestring(at1_rsp).upper()
            finally:
                self.portTimeout = previous_probe_timeout

            elm_detected = "ELM" in identity or "OBDII" in identity
            stn_detected = False
            res_version = ""

            # STI and STP are STN extensions. Do not probe them on STD_USB PIC cables.
            stn_adapter_types = {"OBDLINK", "OBDLINK_EX", "VLINKER", "VGATE", "STN"}
            if elm_detected and str(adapter_type).upper() in stn_adapter_types:
                elm_rsp = self.cmd("STI")
                res_version = clean_bytestring(elm_rsp).replace("\r", "").replace("\n", " ")
                res_version = res_version.replace(">", " ").replace("STI", " ").strip()
                stn_detected = re.search(r"\bSTN\d+\b", res_version, re.IGNORECASE) is not None

            if stn_detected:
                # check STN
                elm_stp_53 = self.cmd("STP 53")
                if '?' not in elm_stp_53:
                    options.opt_stn_basic = True
                print(_("STN connection established"))
                print(_("Version: ") + res_version)
                odblink_meta = res_version.split()
                if len(odblink_meta) >= 2:
                    ic_type = odblink_meta[0]
                    firmware_version = odblink_meta[1]

                    if ic_type.startswith("STN1"):
                        options.elm_uart_buffer_size = 0x1ff
                    elif ic_type.startswith("STN2"):
                        options.elm_uart_buffer_size = 0x3ff

                    try:
                        version_parts = firmware_version.split(".")
                        version_number = int("".join(re.sub(r"\D", "", part) for part in version_parts))
                                                                                                      
                        if version_number >= 420:
                            options.opt_stpx_full = True
                    except Exception as e:
                        print(_("STPX/STN configuration warning: %s") % e)

            if elm_detected or stn_detected:
                options.last_error = ""
                options.elm_failed = False
                self.connectionStatus = True
                rate = speed
                # Save settings only now that ELM communication is confirmed at this speed
                device_key = DeviceManager.normalize_adapter_type(adapter_type)
                confirmed_settings = {
                    'baudrate': speed,
                    'timeout': self.port.settings.get('timeout', 5),
                    'rtscts': self.port.settings.get('rtscts', False),
                    'dsrdtr': self.port.settings.get('dsrdtr', False),
                }
                options.save_device_settings(device_key, confirmed_settings, portName)
                break
            else:
                options.elm_failed = True
                options.last_error = _("No ELM interface on port") + " %s" % portName
                self.__del__()
        try:
            maxspeed = int(maxspeed)
            # if options.opt_stpx_full:
            #    self.port.change_rate(maxspeed)  # 2000000
            # elif self.port.portType == 0:
            #    self.port.change_rate(230400)
        except Exception:
            maxspeed = 0

        device_text_switch = _("OBDLink Connection OK, attempting full speed UART switch")
        text_switch_error = _("Failed to switch OBDLink to ") + str(maxspeed)
        text_optional = _("OBDLink Connection OK, using optimal settings")
        if adapter_type == "OBDLINK":
            print(text_optional)
            if maxspeed > 0 and not options.elm_failed and rate != 2000000:
                try:
                    self.change_device_speed(maxspeed, "OBDLink")
                    print(device_text_switch)
                except Exception:
                    options.elm_failed = True
                    self.connectionStatus = False
                    print(text_switch_error)
        elif adapter_type == "STD_USB":
            print(text_optional.replace("OBDLink", "ELM"))
            if rate != 115200 and maxspeed > 0:
                try:
                    self.change_device_speed(maxspeed, "ELM")
                    print(device_text_switch.replace("OBDLink", "ELM"))
                except Exception:
                    options.elm_failed = True
                    self.connectionStatus = False
                    print(text_switch_error.replace("OBDLink", "ELM"))
            if not options.elm_failed:
                print(_("Connection established successfully"))
        elif adapter_type == "VLINKER":
            print(text_optional.replace("OBDLink", "Vlinker"))
            if 0 < maxspeed != rate:
                try:
                    self.change_device_speed(maxspeed, "Vlinker")
                    print(device_text_switch.replace("OBDLink", "Vlinker"))
                except Exception:
                    options.elm_failed = True
                    self.connectionStatus = False
                    print(text_switch_error.replace("OBDLink", "Vlinker"))
            if not options.elm_failed:
                print(_("Connection established successfully"))
        elif adapter_type == "VGATE":
            print(text_optional.replace("OBDLink", "VGate"))
            if 0 < maxspeed != rate:
                try:
                    self.change_device_speed(maxspeed, "VGate")
                    print(device_text_switch.replace("OBDLink", "Vgate"))
                except Exception:
                    options.elm_failed = True
                    self.connectionStatus = False
                    print(text_switch_error.replace("OBDLink", "VGate"))
        elif adapter_type == "ELS27":
            print(text_optional.replace("OBDLink", "ELS27"))
            if not options.elm_failed:
                # ELS27 V5 specific initialization - set CAN pins 12-13
                try:
                    print(_("Configuring ELS27 V5 CAN pins (12-13)"))
                    # Send ELS27 specific commands for CAN pin configuration
                    self.send_raw("ATSP6")  # Set protocol to CAN
                    self.send_raw("ATSH81")  # Set header for CAN
                    print(_("ELS27 V5 CAN configuration complete"))
                except Exception as e:
                    print(_("ELS27 V5 configuration warning: %s") % e)
                print(_("Connection established successfully"))
        elif adapter_type in ["STD_BT", "STD_WIFI"]:
            print(text_optional.replace("OBDLink", adapter_type))
            if not options.elm_failed:
                print(_("Connection established successfully"))

    def answers_at_this_speed(self):
        """Identify the adapter again, its first answers can be lost or mixed with the end of the previous one."""
        timeout, self.portTimeout = self.portTimeout, 1
        try:
            for _attempt in range(3):
                time.sleep(0.1)
                self.port.clear_input()
                answer = self.send_raw("ATI")
                if "TIMEOUT" not in answer and re.search("ELM|OBD|STN", answer.upper()):
                    self.port.clear_input()
                    return True
            return False
        finally:
            self.portTimeout = timeout

    def change_device_speed(self, baudrate, device_name="ELM"):
        # Unified speed switch for ELM (ATBRD) and STN-based adapters (ST SBR)
        if self.port is None:
            raise Exception(_("Port is None - cannot switch speed"))

        dev = (device_name or "ELM").upper()
        try:
            # STN / VGate / OBDLink style switching
            if dev in ("VGATE", "OBDLINK", "VLINKER", "STN"):
                cmd = "ST SBR " + str(baudrate)
                # Do not wait for the prompt: it is sent at the new speed
                rsp = self.send_raw(cmd, until="OK")
                if "OK" in rsp:
                    print((_("%s switched baudrate OK, changing UART speed now...") % device_name))
                    time.sleep(0.05)
                    self.port.change_rate(baudrate)
                    if self.answers_at_this_speed():
                        return
                    # It may have kept its speed: slower, but it works
                    print(_("Failed to switch OBDLink to ").replace("OBDLink", device_name) + str(baudrate))
                    self.port.change_rate(options.port_speed)
                    if self.answers_at_this_speed():
                        return
                    raise Exception(_("%s does not answer anymore") % device_name)
                else:
                    raise Exception(_("%(device)s speed switch failed: %(answer)s") % {"device": device_name, "answer": rsp})

            # Default: ELM327 ATBRD switching
            if baudrate == 57600:
                atcmd = "ATBRD 45"
            elif baudrate == 115200:
                atcmd = "ATBRD 23"
            elif baudrate == 230400:
                atcmd = "ATBRD 11"
            elif baudrate == 500000:
                atcmd = "ATBRD 8"
            else:
                atcmd = "ATBRD 11"  # 230400

            rsp = self.send_raw(atcmd)
            if "OK" in rsp:
                print(_("%s baudrate switched OK, changing UART speed now...") % device_name)
                self.port.change_rate(baudrate)
                time.sleep(0.5)
                return
            else:
                raise Exception((_("Not supported baudrate %s") % str(baudrate)))

        except Exception:
            raise Exception((_("Not supported baudrate %s") % str(baudrate)))

    def __del__(self):
        if getattr(getattr(self, 'port', None), 'hdr', True) is None:
            # Already closed
            return
        try:
            print(_("ELM reset..."))
            # Check if port exists and is valid before attempting reset
            if hasattr(self, 'port') and self.port is not None and hasattr(self.port, 'write'):
                self.port.write("ATZ\r".encode("utf-8"))
                self.port.close()
        except (AttributeError, OSError, TypeError):
            # Handle all possible errors during cleanup
            pass

    def connectionStat(self):
        if hasattr(self, 'port') and self.port is not None and hasattr(self.port, 'connectionStatus'):
            return self.port.connectionStatus
        return False

    def clear_cache(self):
        ''' Clear L2 cache before screen update
        '''
        self.rsp_cache = {}

    def log_address(self):
        """CAN TX ID of the current ECU for the log (11 or 29 bits), or the raw address."""
        addr = self.currentaddress
        return dnat.get(addr) or dnat_ext.get(addr) or addr or self.failed_address

    def log_request(self, command, response, error):
        """Add a line to ecu_*.txt, the error is empty for a positive response."""
        if self.vf != 0:
            tmstr = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            self.vf.write(";".join((tmstr, self.log_address(), command.replace(" ", ""), response.strip(), error)) + "\n")
            self.vf.flush()

    def adapter_error(self):
        """Error of the adapter in its last answer, like CAN ERROR."""
        for line in clean_answer(None, self.buff):
            if re.search(r"ERROR|NO DATA|BUFFER FULL|UNABLE|BUSY|STOPPED|\?", line):
                return line
        return "TIMEOUT" if "TIMEOUT" in self.buff else "NO RESPONSE"

    def request(self, req, positive='', cache=True, serviceDelay="0"):
        ''' Check if request is saved in L2 cache.
            If not then
              - make real request
              - convert responce to one line
              - save in L2 cache
            returns response without consistency check
        '''
        if cache and req in self.rsp_cache.keys():
            return self.rsp_cache[req]

        # send cmd
        rsp = self.cmd(req, serviceDelay)
        if 'WRONG' in rsp:
            if self.vf != 0:
                self.log_request(req, "", rsp)
            return rsp
        answer = rsp

        # parse responce
        res = ""
        if self.currentprotocol != "can":
            # Trivially reject first line (echo)
            lines = [s.strip() for s in rsp.split('\n')[1:] if '>' not in s and len(s.strip())]
            # "Response pending": the real response follows
            lines = [s for i, s in enumerate(lines) if i == len(lines) - 1 or not is_pending(s)]
            for s in lines:
                res += s + ' '
        else:
            for s in rsp.split('\n'):
                if ':' in s:
                    res += s[2:].strip() + ' '
                else:  # responce consists only from one frame
                    if s.replace(' ', '').startswith(positive.replace(' ', '')):
                        res += s.strip() + ' '

        rsp = res

        # populate L2 cache
        self.rsp_cache[req] = rsp

        # save log

        if self.vf != 0 and not answer.startswith("NR:") and not is_negative(rsp):  # otherwise already logged
            error = "" if is_hex(rsp) else self.adapter_error()
            self.log_request(req, rsp if is_hex(rsp) else "", error)

        return rsp

    def cmd(self, command, serviceDelay="0"):
        command = command.upper()
        tb = options.dtt4all_time()  # start time

        # Ensure time gap between commands
        if ((tb - self.lastCMDtime) < (self.busLoad + self.srvsDelay)) and command.upper()[:2] not in ['AT', 'ST']:
            time.sleep(self.busLoad + self.srvsDelay - tb + self.lastCMDtime)

        tb = options.dtt4all_time()  # renew start time

        # If we use wifi and there was more than keepAlive seconds of silence then reinit tcp
        # lastCMDtime can't be used here: it is reset to 0 on every address change, which
        # would reopen the socket for each scanned ECU.
        if self.port is not None and self.lastIOtime and (tb - self.lastIOtime) > self.keepAlive:
            self.port.init_wifi(True)

        # If we are on CAN and there was more than keepAlive seconds of silence and
        # start_session_can was executed then send startSession command again
        # if ((tb-self.lastCMDtime)>self.keepAlive and self.currentprotocol=="can"
        if ((tb - self.lastCMDtime) > self.keepAlive
                and self.currentprotocol == "can"
                and len(self.startSession) > 0):

            # log KeepAlive event
            if self.lf != 0:
                tmstr = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                self.lf.write("# [" + tmstr + "] KeepAlive\n")
                self.lf.flush()

                # send keepalive
            self.send_cmd(self.startSession)
            self.lastCMDtime = options.dtt4all_time()  # for not to get into infinite loop

        # send command
        cmdrsp = self.send_cmd(command)
        self.lastCMDtime = tc = options.dtt4all_time()

        # add srvsDelay to time gap before send next command
        self.srvsDelay = float(serviceDelay) / 1000.

        # check for negative response
        for line in cmdrsp.split('\n'):
            line = line.strip().upper()
            if line.startswith("7F") and len(line) == 8 and line[6:8] in negrsp.keys():
                print(line, negrsp[line[6:8]])
                if self.lf != 0:
                    self.lf.write("# [" + str(tc - tb) + "] rsp: " + line + ": " + negrsp[line[6:8]] + "\n")
                    self.lf.flush()
                self.log_request(command, line, negrsp[line[6:8]])
        return cmdrsp

    def set_can_timeout(self, value):
        val = value // 4
        if val > 255:
            val = 255
        val = hex(val)[2:].upper().zfill(2)
        self.cmd("AT ST %s" % val)

    def send_cmd(self, command):

        command = command.upper()

        # deal with exceptions
        # boudrate 38400 not enough to read full information about error

        if not options.opt_stpx_full and len(command) == 6 and command[:4] == '1902':
            command = '1902AF'

        if command.upper()[:2] in ["AT", "ST"]:
            return self.send_raw(command)
        if self.currentprotocol != "can":
            return self.send_kline(command)

        if self.ATCFC0:
            return self.send_can_cfc0(command)
        else:
            if options.opt_stpx_full:
                if options.opt_caf:
                    rsp = self.send_can_cfc_caf(command)
                else:
                    rsp = self.send_can_cfc(command)
            else:
                rsp = self.send_can(command)
            if self.error_frame > 0 or self.error_bufferfull > 0:  # then fallback to cfc0
                self.ATCFC0 = True
                self.cmd("AT CFC0")
                rsp = self.send_can_cfc0(command)
            return rsp

    def send_kline(self, command):
        """Send a request on the K-line, the reply begins with its echo.

        An ELM327 only sends 8 bytes there, "?" is its reply to a longer request.
        The STN adapters send it with STPX.
        """
        request = command.replace(' ', '')
        if len(request) <= 2 * KLINE_MAX_BYTES:
            return self.send_raw(command)

        if options.opt_stn_basic:
            # Without the number of replies: "response pending" can come before the real one
            line = "STPX D:" + request
            if len(line) <= options.elm_uart_buffer_size:
                rsp = self.send_raw(line)
            else:
                rsp = self.send_raw("STPX L:%i" % (len(request) // 2))
                if "DATA" in rsp:
                    rsp = self.send_raw(request)
            lines = [s.strip() for s in rsp.split('\n')]
            rsp = '\n'.join([request] + [s for s in lines if s and not s.startswith("STPX")
                                         and s.replace(' ', '') != request])
        else:
            rsp = self.send_raw(command)

        if '?' in rsp:
            options.last_error = _("This adapter cannot send more than 8 bytes on the K-line: use an OBDLink (STN) or J2534 adapter")
            return "WRONG RESPONSE: " + options.last_error
        return rsp

    # Can be used only with OBDLink based ELM
    def send_can_cfc(self, command):
        command = command.strip().replace(' ', '').upper()
        init_command = command
        if len(command) == 0:
            return
        if len(command) % 2 != 0:
            return "ODD ERROR"
        if not all(c in string.hexdigits for c in command):
            return "HEX ERROR"

        request_sid = command[:2].upper()  # save before framing loop modifies command

        # do framing
        raw_command = []
        cmd_len = len(command) // 2
        if cmd_len < 8:  # single frame
            raw_command.append(("%0.2X" % cmd_len) + command)
        else:
            # first frame
            raw_command.append("1" + ("%0.3X" % cmd_len)[-3:] + command[:12])
            command = command[12:]
            # consecutive frames
            frame_number = 1
            while len(command):
                raw_command.append("2" + ("%X" % frame_number)[-1:] + command[:14])
                frame_number = frame_number + 1
                command = command[14:]

        responses = []

        # send frames
        BS = 1  # Burst Size
        ST = 0  # Frame Interval
        Fc = 0  # Current frame
        Fn = len(raw_command)  # Number of frames
        frsp = ''

        if raw_command[Fc].startswith('0') and init_command in list(self.l1_cache.keys()):
            frsp = self.send_raw('STPX D:' + raw_command[Fc] + ',R:' + self.l1_cache[init_command])
        elif raw_command[Fc].startswith('1'):
            frsp = self.send_raw('STPX D:' + raw_command[Fc] + ',R:' + '1')
        else:
            frsp = self.send_raw('STPX D:' + raw_command[Fc])

        while Fc < Fn:
            tb = options.dtt4all_time()  # time of sending (ff)

            if raw_command[Fc][:1] != '2':
                Fc = Fc + 1

            # analyse response
            for s in frsp.split('\n'):
                if s.strip()[:4] == "STPX":  # echo cancelation
                    continue

                s = s.strip().replace(' ', '')
                if len(s) == 0:  # empty string
                    continue

                if all(c in string.hexdigits for c in s):  # some data
                    if s[:1] == '3':  # FlowControl
                        # extract Burst Size
                        BS = s[2:4]
                        if BS == '': BS = '03'
                        BS = int(BS, 16)

                        # extract Frame Interval
                        ST = s[4:6]
                        if ST == '': ST = 'EF'
                        if ST[:1].upper() == 'F':
                            ST = int(ST[1:2], 16) * 100
                        else:
                            ST = int(ST, 16)
                            # print 'BS:',BS,'ST:',ST
                        break  # go to sending consequent frames
                    else:
                        responses.append(s)
                        continue

            # sending consequent frames according to FlowControl
            frames_left = (Fn - Fc)
            cf = min({BS, frames_left})  # number of frames to send without response

            while cf > 0:
                burst_size_command = ''.join(raw_command[Fc: Fc + cf])
                burst_size_command_last_frame = burst_size_command[len(''.join(raw_command[Fc: Fc + cf - 1])):]

                if burst_size_command_last_frame == raw_command[-1]:
                    if init_command in list(self.l1_cache.keys()):
                        burst_size_request = 'STPX D:' + burst_size_command + ",R:" + self.l1_cache[init_command]
                    else:
                        burst_size_request = 'STPX D:' + burst_size_command
                else:
                    burst_size_request = 'STPX D:' + burst_size_command + ",R:1"

                # Ensure time gap between frames according to FlowControl
                tc = options.dtt4all_time()  # current time
                self.screenRefreshTime += ST / 1000.
                if (tc - tb) * 1000. < ST:
                    target_time = options.dtt4all_time() + (ST / 1000. - (tc - tb))
                    while options.dtt4all_time() < target_time:
                        pass
                tb = tc

                frsp = self.send_raw(burst_size_request)
                Fc = Fc + cf
                cf = 0
                if burst_size_command_last_frame == raw_command[-1]:
                    for s in frsp.split('\n'):
                        if s.strip()[:4] == "STPX":  # echo cancelation
                            continue
                        else:
                            responses.append(s)
                            continue

        result = ""
        noerrors = True
        rspLen = 0
        cFrame = 0  # frame counter
        nBytes = 0  # number bytes in response
        nFrames = 0  # numer frames in response

        if len(responses) == 0:  # no data in response
            return ""

        if len(responses) > 1 and responses[0].startswith('037F') and responses[0][6:8] == '78':
            responses = responses[1:]

        if responses[0][:1] == '0':  # single frame (sf)
            nBytes = int(responses[0][1:2], 16)
            rspLen = nBytes
            nFrames = 1
            result = responses[0][2:2 + nBytes * 2]

        elif responses[0][:1] == '1':  # first frame (ff)
            nBytes = int(responses[0][1:4], 16)
            rspLen = nBytes
            nBytes = nBytes - 6  # we assume that it should be more then 7
            nFrames = 1 + nBytes // 7 + bool(nBytes % 7)
            cFrame = 1

            result = responses[0][4:16]

            while cFrame < nFrames:

                # analyse response
                nodataflag = False
                for s in responses:

                    if 'NO DATA' in s:
                        nodataflag = True
                        break

                    s = s.strip().replace(' ', '')
                    if len(s) == 0:  # empty string
                        continue

                    if all(c in string.hexdigits for c in s):  # some data
                        # responses.append(s)
                        if s[:1] == '2':  # consecutive frames (cf)
                            tmp_fn = int(s[1:2], 16)
                            if tmp_fn != (cFrame % 16):  # wrong response (frame lost)
                                self.error_frame += 1
                                noerrors = False
                                continue
                            cFrame += 1
                            result += s[2:16]
                        continue

                if nodataflag:
                    break

        else:  # wrong response (first frame omitted)
            self.error_frame += 1
            noerrors = False

        # Check for negative
        if result[:2] == '7F': noerrors = False

        # populate L1 cache
        if noerrors and init_command[:2] in options.safe_commands:
            self.l1_cache[init_command] = str(nFrames)

        if noerrors and len(result) // 2 >= nBytes:
            # trim padding
            result = result[:rspLen * 2]
            # split by bytes and return
            result = ' '.join(a + b for a, b in zip(result[::2], result[1::2]))
            return result
        else:
            # check for negative response (repeat the same as in cmd())
            # debug
            # print "Size error: ", result
            if result[:2] == '7F' and result[4:6] in list(negrsp.keys()):
                self.log_request(command, result, negrsp[result[4:6]])
                return "NR:" + result[4:6] + ':' + negrsp[result[4:6]]
            else:
                return "WRONG RESPONSE"

    # Can be used only with OBDLink based ELM, wireless especially.
    def send_can_cfc_caf(self, command):
        if len(command) == 0:
            return
        if len(command) % 2 != 0:
            return "ODD ERROR"
        if not all(c in string.hexdigits for c in command):
            return "HEX ERROR"

        STPX = "STPX"
        # Fix for limited UART Tx buffer size
        # https://www.scantool.net/forum/index.php?topic=16631.0
        frsp = ""
        if len(f"{STPX} D:{command}") > options.elm_uart_buffer_size:
            frsp = self.send_raw(f"{STPX} L:{str(int(len(command) / 2))},R:1")
            if "DATA>" not in frsp:
                return ""
            frsp = self.send_raw(command)
        else:
            frsp = self.send_raw(f"{STPX} D:{command},R:1")

        responses = []

        for s in frsp.split('\n'):
            if s.strip()[:4] == STPX:  # echo cancelation
                continue

            s = s.strip().replace(' ', '')
            if len(s) == 0:  # empty string
                continue

            responses.append(s)

        result = ""
        noerrors = True

        if len(responses) == 0:  # no data in response
            return ""

        nodataflag = False
        for s in responses:

            if 'NO DATA' in s:
                nodataflag = True
                break

            if all(c in string.hexdigits for c in s):  # some data
                result = s

        # Check for negative
        if result[:2] == '7F': noerrors = False

        if noerrors:
            # split by bytes and return
            result = ' '.join(a + b for a, b in zip(result[::2], result[1::2]))
            return result
        else:
            # check for negative response (repeat the same as in cmd())
            # debug
            # print "Size error: ", result
            if result[:2] == '7F' and result[4:6] in list(negrsp.keys()):
                self.log_request(command, result, negrsp[result[4:6]])
                return "NR:" + result[4:6] + ':' + negrsp[result[4:6]]
            else:
                return "WRONG RESPONSE"

    def send_can(self, command):
        command = command.strip().replace(' ', '').upper()
        isCommandInCache = command in list(self.l1_cache.keys())

        if len(command) == 0:
            return
        if len(command) % 2 != 0:
            return "ODD ERROR"
        if not all(c in string.hexdigits for c in command):
            return "HEX ERROR"
        
        '''
        captures the SID from the command prior to framing in ELM CAN/UDS communication
          - defined in send_can/send_can_cfc as request_sid = command[:2].upper()
          - used to locate positive responses (SID + 0x40) or 7F negatives
          - referenced during framing and response parsing in CAN logic
        '''
        request_sid = command[:2].upper()  # save before framing loop modifies command

        # do framing
        raw_command = []
        cmd_len = int(len(command) // 2)
        if cmd_len < 8:  # single frame
            # check L1 cache here
            if isCommandInCache and int('0x' + self.l1_cache[command], 16) < 16:
                raw_command.append(("%0.2X" % cmd_len) + command + self.l1_cache[command])
            else:
                raw_command.append(("%0.2X" % cmd_len) + command)
        else:
            # first frame
            raw_command.append("1" + ("%0.3X" % cmd_len)[-3:] + command[:12])
            command = command[12:]
            # consecutive frames
            frame_number = 1
            while len(command):
                raw_command.append("2" + ("%X" % frame_number)[-1:] + command[:14])
                frame_number = frame_number + 1
                command = command[14:]

        responses = []

        # send frames
        for f in raw_command:
            # send next frame
            frsp = self.send_raw(f)
            # analyse response (1 phase)
            for s in frsp.split('\n'):
                if s.strip().replace(' ', '') == f:  # echo cancellation (space-insensitive)
                    continue
                s = s.strip().replace(' ', '')
                if len(s) == 0:  # empty string
                    continue
                if all(c in string.hexdigits for c in s):  # some data
                    if s[:1] == '3':  # flow control, just ignore it in this version
                        continue
                    responses.append(s)

        # analise response (2 phase)
        result = ""
        noerrors = True
        cframe = 0  # frame counter
        nbytes = 0  # number bytes in response
        nframes = 0  # numer frames in response

        if len(responses) == 0:  # no data in response
            return ""

        if len(responses) > 1 and responses[0].startswith('037F') and responses[0][6:8] == '78':
            responses = responses[1:]
            options.opt_n1c = True

        if len(responses) == 1:  # single freme response
            if responses[0][:1] == '0':
                nbytes = int(responses[0][1:2], 16)
                nframes = 1
                result = responses[0][2:2 + nbytes * 2]
            elif responses[0][:1] == '1':
                # Got a multi-frame first frame but no consecutive frames.
                # Likely cause: AT CAF1 still active (AT SP reset it), or flow control failed.
                print(_("send_can: received first frame only — AT CAF0 may have been reset by AT SP, or FC failed"))
                self.error_frame += 1
                noerrors = False
            else:  # wrong response (not all frames received)
                # Likely cause: AT CAF1 active — response lacks ISO-TP length prefix.
                print(_("send_can: unexpected response byte %s — check AT CAF0 is active") % f'0x{responses[0][:2]}')
                self.error_frame += 1
                noerrors = False
        else:  # multiple frames received
            if responses[0][:1] == '0':
                # All received frames are single-frames. This happens when the ECU
                # continuously broadcasts on its TX CAN ID (e.g. UCH J84 on 0x765).
                # Search for a frame whose payload matches the expected positive-response
                # SID (request_sid + 0x40) or a UDS negative response (7F).
                # Fall back to responses[0] if none found.
                try:
                    expected_pos = "%02X" % (int(request_sid, 16) + 0x40)
                except ValueError:
                    expected_pos = ""
                diagnostic_frame = None
                for resp in responses:
                    if resp[:1] != '0':
                        continue
                    frame_len = int(resp[1:2], 16) if resp[1:2] else 0
                    payload = resp[2:2 + frame_len * 2].upper()
                    if (expected_pos and payload[:2] == expected_pos) or payload[:2] == '7F':
                        diagnostic_frame = resp
                        break
                if diagnostic_frame is not None:
                    nbytes = int(diagnostic_frame[1:2], 16)
                    nframes = 1
                    result = diagnostic_frame[2:2 + nbytes * 2]
                else:
                    # No single-frame match; check if broadcasts precede a multi-frame response
                    first_frame_idx = next(
                        (i for i, r in enumerate(responses) if r[:1] == '1'), None
                    )
                    if first_frame_idx is not None:
                        ff = responses[first_frame_idx]
                        nbytes = int(ff[1:4], 16)
                        nframes = nbytes / 7 + 1
                        cframe = 1
                        result = ff[4:16]
                        for fr in responses[first_frame_idx + 1:]:
                            if fr[:1] == '2':
                                tmp_fn = int(fr[1:2], 16)
                                if tmp_fn != (cframe % 16):
                                    self.error_frame += 1
                                    noerrors = False
                                    continue
                                cframe += 1
                                result += fr[2:16]
                            else:
                                self.error_frame += 1
                                noerrors = False
                    else:
                        # Fall back: use first frame (broadcast data, no real response)
                        nbytes = int(responses[0][1:2], 16)
                        nframes = 1
                        result = responses[0][2:2 + nbytes * 2]
            elif responses[0][:1] == '1':  # first frame of a multi-frame message
                nbytes = int(responses[0][1:4], 16)
                nframes = nbytes // 7 + 1
                cframe = 1
                result = responses[0][4:16]

                for fr in responses[1:]:
                    if fr[:1] == '2':  # consecutive frames
                        tmp_fn = int(fr[1:2], 16)
                        if tmp_fn != (cframe % 16):  # wrong response (frame lost)
                            self.error_frame += 1
                            noerrors = False
                            continue
                        cframe += 1
                        result += fr[2:16]
                    else:  # wrong response
                        self.error_frame += 1
                        noerrors = False
            else:  # wrong response (first frame omitted)
                self.error_frame += 1
                noerrors = False

        # check for negative response, logged below
        if result[:2] == '7F':
            noerrors = False

        # populate L1 cache
        if noerrors and command[:2] in options.safe_commands and not options.opt_n1c:
            self.l1_cache[command] = str(hex(nframes))[2:].upper()

        if len(result) // 2 >= nbytes and noerrors:
            # trim padding
            result = result[:nbytes * 2]
            # split by bytes and return
            result = ' '.join(a + b for a, b in zip(result[::2], result[1::2]))
            return result
        else:
            # check for negative response (repeat the same as in cmd())
            if result[:2] == '7F' and result[4:6] in list(negrsp.keys()):
                self.log_request(command, result, negrsp[result[4:6]])
                return "NR:" + result[4:6] + ':' + negrsp[result[4:6]]
            else:
                return "WRONG RESPONSE"

    def send_can_cfc0(self, command):
        command = command.strip().replace(' ', '').upper()
        if len(command) == 0:
            return
        if len(command) % 2 != 0:
            return "ODD ERROR"
        if not all(c in string.hexdigits for c in command):
            return "HEX ERROR"
        # do framing
        raw_command = []
        cmd_len = len(command) // 2
        if cmd_len < 8:  # single frame
            raw_command.append(("%0.2X" % cmd_len) + command)
        else:
            # first frame
            raw_command.append("1" + ("%0.3X" % cmd_len)[-3:] + command[:12])
            command = command[12:]
            # consecutive frames
            frame_number = 1
            while len(command):
                raw_command.append("2" + ("%X" % frame_number)[-1:] + command[:14])
                frame_number = frame_number + 1
                command = command[14:]
        responses = []
        # send frames
        BS = 1  # Burst Size
        ST = 0  # Frame Interval
        Fc = 0  # Current frame
        Fn = len(raw_command)  # Number of frames
        if Fn > 1 or len(raw_command[0]) > 15:
            # set elm timeout to minimum among 3 values
            #   1) 300ms constant
            #   2) 2 * self.response_time in ms
            #   3) 4.7s // (number of frames in cmd) (5s session timeout - 300ms safety gap - 16ms windows timer discrete)
            min_tout = min(300, 2 * self.response_time * 1000, 4700. // len(raw_command) - 16)
            if min_tout < 4:
                min_tout = 4  # not less than 4ms
            self.elmTimeout = hex(int(min_tout // 4))[2:].zfill(2)
            self.send_raw('ATST' + self.elmTimeout)
            self.send_raw('ATAT1')

        while Fc < Fn:
            # enable responses
            frsp = ''
            if not self.ATR1:
                frsp = self.send_raw('AT R1')
                self.ATR1 = True
            tb = options.dtt4all_time()  # time of sending (ff)
            if Fn > 1 and Fc == (Fn - 1):  # set elm timeout to maximum for last response on long command
                self.send_raw('ATSTFF')
                self.send_raw('ATAT1')
            if (Fc == 0 or Fc == (Fn - 1)) and len(
                    raw_command[Fc]) < 16:  # first or last frame in command and len<16 (bug in ELM)
                frsp = self.send_raw(raw_command[Fc] + '1')  # we'll get only 1 frame: nr, fc, ff or sf
            else:
                frsp = self.send_raw(raw_command[Fc])
            Fc = Fc + 1
            # analyse response
            # first pass. We have to left only response data frames
            s0 = []
            for s in frsp.upper().split('\n'):
                if s.strip()[:len(raw_command[Fc - 1])] == raw_command[Fc - 1]:  # echo cancellation
                    continue
                s = s.strip().replace(' ', '')
                if len(s) == 0:  # empty string
                    continue
                if all(c in string.hexdigits for c in s):  # some data
                    s0.append(s)

            # second pass. Now we may check if 7Fxx78 is a last or not
            for s in s0:
                if s[:1] == '3':  # FlowControl
                    # extract Burst Size
                    BS = s[2:4]
                    if BS == '': BS = '03'
                    BS = int(BS, 16)
                    # extract Frame Interval
                    ST = s[4:6]
                    if ST == '': ST = 'EF'
                    if ST[:1].upper() == 'F':
                        ST = int(ST[1:2], 16) * 100
                    else:
                        ST = int(ST, 16)
                        # print 'BS:',BS,'ST:',ST
                    break  # go to sending consequent frames
                elif len(responses) > 1 and responses[0].startswith('037F') and responses[0][6:8] == '78':
                    responses = responses[1:]
                else:
                    responses.append(s)
                    continue
            # sending consequent frames according to FlowControl
            cf = min({BS - 1, (Fn - Fc) - 1})  # number of frames to send without response
            # disable responses
            if cf > 0:
                if self.ATR1:
                    frsp = self.send_raw('AT R0')
                    self.ATR1 = False
            while cf > 0:
                cf = cf - 1
                # Ensure time gap between frames according to FlowControl
                tc = options.dtt4all_time()  # current time
                if (tc - tb) * 1000. < ST:
                    time.sleep(ST / 1000. - (tc - tb))
                tb = tc
                frsp = self.send_raw(raw_command[Fc])
                Fc = Fc + 1
        # now we are going to receive data. st or ff should be in responses[0]
        if len(responses) != 1:
            # print "Something went wrong. len responces != 1"
            return "WRONG RESPONSE"
        result = ""
        noErrors = True
        rspLen = 0
        cFrame = 0  # frame counter
        nBytes = 0  # number bytes in response
        nFrames = 0  # numer frames in response
        if responses[0][:1] == '0':  # single frame (sf)
            nBytes = int(responses[0][1:2], 16)
            rspLen = nBytes
            nFrames = 1
            result = responses[0][2:2 + nBytes * 2]
        elif responses[0][:1] == '1':  # first frame (ff)
            nBytes = int(responses[0][1:4], 16)
            rspLen = nBytes
            nBytes = nBytes - 6  # we assume that it should be more than 7
            nFrames = 1 + nBytes // 7 + bool(nBytes % 7)
            cFrame = 1
            result = responses[0][4:16]
            # receiving consecutive frames
            # while len (result) / 2 < nBytes:
            while cFrame < nFrames:
                # now we should send ff
                sBS = hex(min({nFrames - cFrame, 0x7}))[2:]
                frsp = self.send_raw('300' + sBS + '00' + sBS)
                nodataflag = False
                received = cFrame
                for s in frsp.split('\n'):
                    if s.strip()[:len(raw_command[Fc - 1])] == raw_command[Fc - 1]:  # echo cancellation
                        continue
                    if 'NO DATA' in s:
                        nodataflag = True
                        break
                    s = s.strip().replace(' ', '')
                    if len(s) == 0:  # empty string
                        continue
                    if all(c in string.hexdigits for c in s):  # some data
                        responses.append(s)
                        if s[:1] == '2':  # consecutive frames (cf)
                            tmp_fn = int(s[1:2], 16)
                            if tmp_fn != (cFrame % 16):  # wrong response (frame lost)
                                self.error_frame += 1
                                noErrors = False
                                continue
                            cFrame += 1
                            result += s[2:16]
                        continue

                if nodataflag or cFrame == received:
                    # The ECU is silent or a frame is lost: asking again would never end
                    break
            if len(result) // 2 < rspLen:
                noErrors = False
        else:  # wrong response (first frame omitted)
            self.error_frame += 1
            noErrors = False
        if len(result) // 2 >= nBytes and noErrors and result[:2] != '7F':
            result = result[:rspLen * 2]
            result = ' '.join(a + b for a, b in zip(result[::2], result[1::2]))
            return result
        else:
            if result[:2] == '7F' and result[4:6] in list(negrsp.keys()):
                self.log_request(command, result, negrsp[result[4:6]])
                return "NR:" + result[4:6] + ':' + negrsp[result[4:6]]
            else:
                return "WRONG RESPONSE"

    def drop_late_reply(self):
        """The reply of a command which timed out would be taken for the one of the next command"""
        if not self.waitLateReply or options.simulation_mode:
            return
        self.waitLateReply = False
        reply = self.port.expect('>', self.portTimeout)
        if '>' in reply:
            self.lateCommands = ()
            self.log_late_reply(reply)

    def is_late_reply(self, command, reply):
        """Recognize the reply of a previous command: it begins with the echo of this command"""
        if not self.lateCommands or '>' not in reply:
            return False
        lines = [line.replace(' ', '').strip('>\r') for line in reply.split('\n')]
        if command.replace(' ', '') in lines:
            return False
        for i, late in enumerate(self.lateCommands):
            if late.replace(' ', '') in lines:
                self.lateCommands = self.lateCommands[i + 1:]
                return True
        return False

    def log_late_reply(self, reply):
        if self.lf != 0:
            self.lf.write("# Late reply ignored: " + format_answer("", reply) + "\n")
            self.lf.flush()

    def send_raw(self, command, until='>'):
        command = command.upper()
        self.drop_late_reply()
        tb = options.dtt4all_time()  # start time
        # save command to log
        if self.lf != 0:
            tmstr = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            self.lf.write("> [" + tmstr + "] Request: " + command + "\n")
            self.lf.flush()
        # send command
        if not options.simulation_mode:
            self.port.write(str(command + "\r").encode("utf-8"))  # send command
        # receive and parse responce
        waiting_since = tb
        while True:
            tc = options.dtt4all_time()
            if options.simulation_mode:
                break
            self.buff = self.port.expect(until, self.portTimeout)
            tc = options.dtt4all_time()
            if self.is_late_reply(command, self.buff):
                self.log_late_reply(self.buff)
                waiting_since = tc
                continue
            if (tc - waiting_since) > self.portTimeout and "TIMEOUT" not in self.buff:
                self.buff += "TIMEOUT"
            if "TIMEOUT" in self.buff:
                self.error_timeout += 1
                if until == '>' and '>' not in self.buff:
                    # Wait only once, not before every command of a disconnected adapter
                    self.waitLateReply = not self.lateCommands
                    self.lateCommands = (*self.lateCommands, command)[-20:]
                break
            if self.lateCommands and '>' in self.buff:
                # The replies arrive in order: only the one of the same command can still be late
                self.lateCommands = (command,) if command in self.lateCommands else ()
            if command in self.buff:
                break
            # ELM prompt received — adapter is done responding even if echo was off
            # (some VLinker/clone adapters reset echo state on atpc, so AT E1 response
            # won't contain the command echo; looping again would block for portTimeout)
            if '>' in self.buff:
                break
            elif self.lf != 0:
                tmstr = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                self.lf.write("< [" + tmstr + "] Response: " + format_answer(command, self.buff) + "\n<shifted> Request: " + command + "\n")
                self.lf.flush()
        # count errors
        if "?" in self.buff:
            self.error_question += 1
        if "BUFFER FULL" in self.buff:
            self.error_bufferfull += 1
        if "NO DATA" in self.buff:
            self.error_nodata += 1
        if "RX ERROR" in self.buff:
            self.error_rx += 1
        if "CAN ERROR" in self.buff:
            self.error_can += 1
        self.lastIOtime = tc
        roundtrip = tc - tb
        self.screenRefreshTime += roundtrip
        if command[0].isdigit() or command.startswith('STPX'):
            self.response_time = ((self.response_time * 9) + roundtrip) / 10
        # save responce to log
        if self.lf != 0:
            self.lf.write("< [" + str(round(roundtrip, 3)) + "] Response: " + format_answer(command, self.buff) + "\n")
            self.lf.flush()
        return self.buff

    def close_protocol(self):
        self.cmd("ATPC")

    def start_session_can(self, start_session):
        self.startSession = start_session
        retcode = self.cmd(self.startSession)
        if retcode.startswith('50'):
            return True
        return False

    def init_can_sniffer(self, filter_addr, br):
        if options.simulation_mode:
            return

        self.cmd('AT WS')
        self.cmd("AT E1")
        self.cmd("AT L0")
        self.cmd("AT H0")
        self.cmd("AT D0")
        if br == 250000:
            self.cmd("AT SP 8")
        else:
            self.cmd("AT SP 6")
        self.cmd("AT S0")
        self.cmd("AT AL")
        self.cmd("AT CAF0")
        if filter_addr:
            self.cmd("AT CRA " + filter_addr[-3:])

    def monitor_can_bus(self, callback):
        if options.simulation_mode:
            pass
        else:
            self.port.write("AT MA\r".encode('utf-8'))
            stream = ""
            while not self.monitorstop:
                byte = self.port.read()
                if byte == '\r' or byte == '<' or byte == '\n':
                    if stream == "AT MA" or stream == "DATA ERROR":
                        # Prefiltering echo and error reports (if any)
                        stream = ""
                        continue

                    # Ok to handle stream
                    callback(stream)
                    stream = ""
                elif byte == ">":
                    break
                if byte:
                    stream += byte

            self.port.write("AT\r".encode('utf-8'))
            self.port.expect('>')

    def init_can(self):
        self.currentprotocol = "can"
        self.busLoad = 0
        self.currentaddress = "7e0"  # init add not change this
        self.startSession = ""
        self.lastCMDtime = 0
        self.l1_cache = {}
        if self.lf != 0:
            tmstr = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            self.lf.write('#' * 60 + "\n# [" + tmstr + "] Init CAN\n" + '#' * 60 + "\n")
            self.lf.flush()
        self.cmd("AT WS")
        self.cmd("AT E1")
        self.cmd("AT S0")
        self.cmd("AT H0")
        self.cmd("AT L0")
        self.cmd("AT AL")
        self.cmd("AT CAF0")

        if options.opt_stpx_full and options.opt_caf and not self.ATCFC0:
            self.cmd("AT CAF1")
            self.cmd("STCSEGR 1")
            self.cmd("STCSEGT 1")
        else:
            self.cmd("AT CAF0")
        if self.ATCFC0:
            self.cmd("AT CFC0")
        else:
            self.cmd("AT CFC1")
        self.lastCMDtime = 0

    def set_can_addr(self, addr, ecu, canline=0):
        if self.currentprotocol == "can" and self.currentaddress == addr and self.canline == canline:
            return

        if canline == -1:
            canline = 0

        if self.lf != 0:
            self.lf.write('#' * 60 + "\n# Connect to: [" + clean_bytestring(
                ecu['ecuname']) + "] Addr: " + addr + "\n" + '#' * 60 + "\n")
            self.lf.flush()

        self.currentprotocol = "can"
        self.currentaddress = addr
        self.startSession = ""
        self.lastCMDtime = 0
        self.l1_cache = {}
        self.canline = canline

        if 'idTx' in ecu and 'idRx' in ecu:
            TXa = ecu['idTx']
            RXa = ecu['idRx']
        elif addr in dnat and addr in snat:
            # addr is a logical ECU address (dnat key); look up the CAN TX/RX IDs directly
            TXa = dnat[addr]
            RXa = snat[addr]
        elif addr in dnat_ext and addr in snat_ext:
            TXa = dnat_ext[addr]
            RXa = snat_ext[addr]
        elif get_can_addr(addr) is not None and get_can_addr_snat(addr) is not None:
            # addr is a CAN TX ID (dnat value); reverse-lookup to get key
            TXa = get_can_addr(addr)
            RXa = get_can_addr_snat(addr)
            self.currentaddress = addr
        elif get_can_addr_ext(addr) is not None and get_can_addr_snat_ext(addr) is not None:
            TXa = get_can_addr_ext(addr)
            RXa = get_can_addr_snat_ext(addr)
        else:
            TXa = 'undefined'
            RXa = 'undefined'

        if len(RXa) == 8:
            self.cmd("AT CP " + TXa[:2])
            self.cmd("AT SH " + TXa[2:])
        else:
            self.cmd("AT SH " + TXa)

        self.cmd("AT FC SH " + TXa)
        self.cmd("AT FC SD 30 00 00")  # status BS STmin
        self.cmd("AT FC SM 1")
        self.cmd("AT ST FF")  # reset adaptive timing step 1
        self.cmd("AT AT 0")  # r

        # print("TESTE CANLINE > "  + str(canline))

        if canline == 0:
            if 'brp' in list(ecu.keys()) and '1' in ecu['brp'] and '0' in ecu['brp']:  # double brp
                ecu['brp'] = self.detect_can_speed(TXa, RXa)
            else:  # not double brp
                if 'brp' in list(ecu.keys()) and '1' in ecu['brp']:
                    self.set_can_250(TXa)
                else:
                    self.set_can_500(TXa)
        elif canline == 1:
            self.set_can_500(TXa)
        elif canline == 2:
            self.set_can_250(TXa)

        # Re-apply formatting settings after AT SP, because some ELM327 clones
        # (including VLinker FS) reset CAF/S/AL to defaults when the protocol changes.
        # send_can adds ISO-TP length prefixes itself and needs CAF0 (off), S0 (no
        # spaces for reliable echo cancellation), and AL (allow long messages).
        self.cmd("AT CAF0")
        self.cmd("AT S0")
        self.cmd("AT AL")

        if options.cantimeout > 0:
            self.set_can_timeout(options.cantimeout)

        self.cmd("AT AT 1")  # reset adaptive timing step 3
        self.cmd("AT CRA " + RXa)

        if options.opt_stpx_full and options.opt_caf:
            self.cmd("STCFCPA " + TXa + ", " + RXa)

        return TXa, RXa

    @staticmethod
    def is_can_probe_reply(response):
        """True when the probe got a real diagnostic answer from the ECU.

        Only a positive (50 C0) or negative (7F 10) reply to 10 C0 proves that the
        bus speed is right. Error strings differ between adapters (CAN ERROR,
        BUS ERROR, <RX ERROR, BUFFER FULL, NO DATA...), so they are not trusted.
        """
        if not response:
            return False
        data = response.upper().replace(' ', '')
        return '50C0' in data or '7F10' in data

    def probe_can_reply(self, RXa):
        # The probe frame carries its own ISO-TP length byte (02), so the adapter
        # must not add one, and it must listen to this ECU's reply ID.
        self.cmd("AT CAF0")
        self.cmd("AT CRA " + RXa)
        return self.is_can_probe_reply(self.send_raw("0210C0"))

    def detect_can_speed(self, TXa, RXa):
        """Choose 250K or 500K for an ECU file whose bus speed is unknown.

        Returns the brp value: '1' for 250 kbit/s, '0' for 500 kbit/s.
        250K is used only when the ECU answers at 250K; otherwise 500K, the
        default before v3.1.4. A speed is cached only once the ECU has answered.
        """
        if TXa in self.can_speed_cache:
            brp = self.can_speed_cache[TXa]
            if brp == '1':
                self.set_can_250(TXa)
            else:
                self.set_can_500(TXa)
            return brp

        if self.lf != 0:
            self.lf.write('#' * 60 + "\n#    Unknown CAN speed, try CAN250 and then CAN500\n" + '#' * 60 + "\n")
            self.lf.flush()

        self.set_can_250(TXa)
        if self.probe_can_reply(RXa):
            self.can_speed_cache[TXa] = '1'
            return '1'

        self.set_can_500(TXa)
        if self.probe_can_reply(RXa):
            self.can_speed_cache[TXa] = '0'
        return '0'

    def set_can_250(self, addr='ABC'):
        if len(addr) == 3:
            if options.opt_can2 and options.opt_stn_basic:
                self.cmd("STP 53")
                self.cmd("STPBR 250000")
                tmprsp = self.send_raw("0210C0")
                if not 'CAN ERROR' in tmprsp: return
            self.cmd("AT SP 8")
        else:
            if options.opt_can2 and options.opt_stn_basic:
                self.cmd("STP 54")
                self.cmd("STPBR 250000")
                tmprsp = self.send_raw("0210C0")
                if not 'CAN ERROR' in tmprsp: return
            self.cmd("AT SP 9")

    def set_can_500(self, addr='ABC'):
        if len(addr) == 3:
            if options.opt_can2 and options.opt_stn_basic:  # for STN with FORD MS-CAN support and pinout changed by soldering
                self.cmd("STP 53")
                self.cmd("STPBR 500000")
                tmprsp = self.send_raw("0210C0")  # send anything
                if not 'CAN ERROR' in tmprsp: return
            self.cmd("AT SP 6")
        else:
            if options.opt_can2 and options.opt_stn_basic:
                self.cmd("STP 54")
                self.cmd("STPBR 500000")
                tmprsp = self.send_raw("0210C0")
                if not 'CAN ERROR' in tmprsp: return
            self.cmd("AT SP 7")

    def start_session_iso(self, start_session):
        self.startSession = start_session

        if len(self.startSession) > 0:
            self.lastinitrsp = self.cmd(self.startSession)
            # The first line is the echo of the request
            return any(s.strip().startswith('50') for s in self.lastinitrsp.split('\n')[1:])

    def init_iso(self):
        if self.currentprotocol == "iso":
            # Close the previous session, before the adapter forgets its ECU
            self.cmd("82")
        self.busLoad = 0
        self.currentprotocol = ""
        self.currentsubprotocol = ""
        self.currentaddress = ""
        self.startSession = ""
        self.lastCMDtime = 0
        self.lastinitrsp = ""
        if self.lf != 0:
            tmstr = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            self.lf.write('#' * 60 + "\n# [" + tmstr + "] Init ISO\n" + '#' * 60 + "\n")
            self.lf.flush()
        self.cmd("AT WS")
        self.cmd("AT E1")
        self.cmd("AT S1")
        self.cmd("AT L1")
        self.cmd("AT D1")
        # Others ...
        # self.cmd("AT H0")  # headers off
        # self.cmd("AT AL")  # Allow Long (>7 byte) messages
        # self.cmd("AT KW0") # disables Key Bytes verification

    def set_iso8_addr(self, addr, ecu):
        if self.currentprotocol == "iso8" and self.currentaddress == addr and self.currentsubprotocol == ecu['protocol']:
            return True

        if self.lf != 0:
            self.lf.write(
                '#' * 60 + "\n# Connect to: [" + clean_bytestring(ecu['ecuname']) + "] Addr: " + addr + " Protocol: " +
                ecu['protocol'] + "\n" + '#' * 60 + "\n")
            self.lf.flush()

        self.currentprotocol = ""
        self.currentsubprotocol = ""
        self.currentaddress = ""
        self.failed_address = addr
        self.startSession = ""
        self.lastCMDtime = 0
        self.lastinitrsp = ""

        self.cmd("AT SH 81 " + addr + " F1")     # set address
        self.cmd("AT SW 96")                     # wakeup message period 3 seconds
        self.cmd("AT WM 81 " + addr + " F1 3E")  # set wakeup message
        self.cmd("AT IB10")                      # baud rate 10400
        self.cmd("AT ST FF")                     # set timeout to 1 second
        self.cmd("AT SP 3")
        self.cmd("AT AT 0")                      # disable adaptive timing
        self.cmd("AT H0")                        # headers off
        self.cmd("AT AL")                        # Allow Long (>7 byte) messages
        self.cmd("AT KW0")                       # disables Key Bytes verification
        self.busLoad = kline_delay(ecu)
        slowinit_addr = ecu.get("slowInit") or addr
        self.cmd("AT IIA " + slowinit_addr)
        self.lastinitrsp = self.cmd("AT SI")     # ISO8 needs slow init

        if "OK" not in self.lastinitrsp:
            self.cmd("AT AT 1")                  # leave if fail enable adaptive timing
            return False

        if not is_slow_ecu(ecu):
            self.cmd("AT AT 1")                  # enable adaptive timing

        # Commit session state only after successful initialization
        self.currentprotocol = "iso8"
        self.currentsubprotocol = ecu['protocol']
        self.currentaddress = addr
        return True

    def set_iso_addr(self, addr, ecu):
        if self.currentprotocol == "iso" and self.currentaddress == addr and self.currentsubprotocol == ecu['protocol']:
            return True

        if self.lf != 0:
            self.lf.write(
                '#' * 60 + "\n# Connect to: [" + clean_bytestring(ecu['ecuname']) + "] Addr: " + addr + " Protocol: " +
                ecu['protocol'] + "\n" + '#' * 60 + "\n")
            self.lf.flush()

        self.currentprotocol = ""
        self.currentsubprotocol = ""
        self.currentaddress = ""
        self.failed_address = addr
        self.startSession = ""
        self.lastCMDtime = 0
        self.lastinitrsp = ""

        self.cmd("AT SH 81 " + addr + " F1")        # set address
        self.cmd("AT SW 96")                        # wakeup message period 3 seconds
        self.cmd("AT WM 81 " + addr + " F1 3E")     # set wakeup message
        self.cmd("AT IB10")                         # baud rate 10400
        self.cmd("AT ST FF")                        # set timeout to 1 second
        self.cmd("AT AT 0")                         # disable adaptive timing
        self.cmd("AT H0")                           # headers off
        self.cmd("AT AL")                           # Allow Long (>7 byte) messages
        self.cmd("AT KW0")                          # the key bytes of some ECUs are not the ones of the standard
        self.busLoad = kline_delay(ecu)

        if options.opt_si:
            self.cmd("AT SP 4")                     # slow init mode 4
            self.cmd("AT IIA " + addr)              # address for slow init
            self.lastinitrsp = self.cmd("AT SI")    # for slow init mode 4

        if ('OK' not in self.lastinitrsp) or (not options.opt_si):
            # ecu['protocol'] = '' # XXX not sure why we do this
            if self.lf != 0:
                self.lf.write('### Try fast init\n')
                self.lf.flush()
            self.cmd("AT SP 5")  # fast init mode 5
            self.lastinitrsp = self.cmd("AT FI")    # perform fast init mode 5

            # Some STN adapters (vLinker FS) fail with BUS INIT: FB ERROR when
            # fast init is the first bus activity. A slow init attempt, even a
            # failed one, lets the next fast init succeed (issue #1969).
            if not options.opt_si and "ERROR" in self.lastinitrsp:
                if self.lf != 0:
                    self.lf.write('### Fast init failed: try slow init, then fast init again\n')
                    self.lf.flush()
                self.cmd("AT SP 4")
                self.cmd("AT IIA " + addr)
                self.lastinitrsp = self.cmd("AT SI")
                if 'OK' not in self.lastinitrsp:
                    self.cmd("AT SP 5")
                    self.lastinitrsp = self.cmd("AT FI")

        if 'OK' not in self.lastinitrsp:
            self.cmd("AT AT 1")                     # leave if fail enable adaptive timing
            return False

        if not is_slow_ecu(ecu):
            self.cmd("AT AT 1")  # enable adaptive timing

        # Commit session state only after successful initialization
        self.currentprotocol = "iso"
        self.currentsubprotocol = ecu['protocol']
        self.currentaddress = addr

        self.cmd("81")                              # start session
        return True

def clean_answer(command, answer):
    """Lines of an answer, without the echo of the command, the prompt and the empty lines."""
    lines = [line.strip() for line in re.split(r"[\r\n>]+", answer.replace("\0", "").replace("TIMEOUT", ""))]
    if command in lines:
        lines = lines[lines.index(command) + 1:]
    return [line for line in lines if line]


def format_answer(command, answer):
    """Answer for the log: on the same line, or one line per frame if there are several ones."""
    lines = clean_answer(command, answer)
    if "TIMEOUT" in answer:
        lines.append("TIMEOUT")
    return "\n    ".join(lines) or "(empty)"


def elm_checker(port, speed, adapter, logview, app):
    """Enhanced ELM327 checker with better error handling and device detection"""
    good = 0
    total = 0
    pycom = 0
    vers = ''

    try:
        # Check for saved settings first, use optimal settings as fallback
        device_key = DeviceManager.normalize_adapter_type(adapter)
        saved_settings = options.get_device_settings(device_key, port)

        if saved_settings and 'baudrate' in saved_settings:
            settings = saved_settings
            speed = settings.get('baudrate', speed)
            logview.append(_("Using saved device settings"))
        else:
            settings = DeviceManager.get_optimal_settings(adapter)
            speed = settings.get('baudrate', speed)
            logview.append(_("Using optimal device settings"))

        logview.append(_("Connecting to device at port: ") + str(port))
        logview.append(_("Using baudrate: ") + str(speed))

        # For ELS27 adapters, do a quick pre-test to verify device presence
        if adapter == "ELS27":
            logview.append(_("Testing for ELS27 device..."))
            app.processEvents()  # Update UI
            is_els27, response = is_els27_device(port, timeout=3)
            if is_els27:
                logview.append(_("ELS27 device detected: ") + response)
                # Extract baud rate from response if found
                if "at " in response.lower() and "baud" in response.lower():
                    try:
                        baud_str = response.lower().split("at ")[1].split(" baud")[0]
                        detected_baud = int(baud_str)
                        if detected_baud != speed:
                            logview.append(_("Using detected baud rate: ") + str(detected_baud))
                            speed = detected_baud
                    except Exception:
                        pass
            else:
                logview.append(_("Warning: No ELS27 response detected"))
                logview.append(_("Will attempt connection anyway..."))

        options.elm = ELM(port, speed, adapter)

        if options.elm_failed:
            logview.append(_("Connection failed: ") + str(options.last_error))
            return False

        options.elm.portTimeout = 5

        # Test basic connectivity
        logview.append(_("Testing basic connectivity..."))
        test_response = options.elm.send_raw("ATZ")  # Reset command
        if not test_response or "ELM" not in test_response.upper():
            logview.append(_("Warning: Device may not be ELM327 compatible"))
        else:
            logview.append(_("ELM327 device detected successfully"))

        # Get version information
        version_response = options.elm.send_raw("ATI")
        if version_response:
            vers = " ".join(clean_answer("ATI", version_response))
            logview.append(_("Device version: ") + vers)

    except Exception as e:
        logview.append(_("Connection error: ") + str(e))
        return False

    for st in cmdb.split('#'):
        cm = st.split(';')

        if len(cm) > 1:
            cmd0 = cm[0].strip()
            cmd1 = cm[1].upper().strip()
            cmd2 = cm[2].upper().strip()

            if 'C' not in cmd1:
                continue

            if len(cmd2) > 1:
                # The commands without "A" listen to the bus until they are interrupted
                options.elm.portTimeout = 5 if 'A' in cmd1 else 2
                resp = options.elm.send_raw(cmd2).upper()
                if 'TIMEOUT' in resp:
                    # Interrupt it. Otherwise, the next command does it: it is lost, and every
                    # following answer is taken for the one of another command.
                    options.elm.port.write(" ")
                    options.elm.port.expect('>', 1)

                if 'H' in cmd1:
                    continue

                total += 1
                if '?' in resp:
                    status, color = _('FAIL'), 'red'
                    if 'P' in cmd1:
                        pycom += 1
                # Timeout is not an error
                elif 'TIMEOUT' in resp:
                    status, color = _('OK/TIMEOUT'), 'green'
                    good += 1
                    vers = cmd0
                else:
                    status, color = _('OK'), 'green'
                    good += 1
                    vers = cmd0

                # One line for each command, and one more for each other line of its answer
                answer = [line for line in clean_answer(cmd2, resp) if line not in ('OK', '?')]
                start = "%-6s%-18s%-14s" % (cmd0, cmd2, '[' + status + ']')
                print((start + ("\n" + " " * len(start)).join(answer)).rstrip())

                logview.append("%5s %10s <font color=%s>[%s]</font>" % (cmd0, cmd2, color, status))
                app.processEvents()

    options.elm.__del__()

    if pycom > 0:
        logview.append('<font color=red>' + _('Incompatible adapter on ARM core') + '</font> \n')
    logview.append(
        _('Result: ') + str(good) + _(' succeeded from ') + str(total) + '\n' + _('ELM Max version:') + vers + '\n')
    return True
